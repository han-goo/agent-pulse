#!/usr/bin/env python3
"""Agent Pulse — understand your work across local AI agents.

Pipeline: discover -> read sources -> normalize -> understand -> aggregate
-> apply corrections -> infer importance -> recommend -> report.

Subcommands:
    scan     run the full pipeline and write a report / JSON snapshot
    brief    export full evidence briefs for agent semantic assessment
    doctor   list what was discovered and how each source can be read
    import   read an official export from an encrypted product
    correct  save a user correction (completed | unrelated | not_important)

Standard library only. All source data is opened read-only.
"""
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import corrections as corrections_mod  # noqa: E402
import classify as classify_mod  # noqa: E402
import briefing as briefing_mod  # noqa: E402
import discovery as discovery_mod  # noqa: E402
import importer  # noqa: E402
import normalize as normalize_mod  # noqa: E402
import recommend as recommend_mod  # noqa: E402
import report as report_mod  # noqa: E402
import understand as understand_mod  # noqa: E402
from aggregate import aggregate  # noqa: E402
from infer import infer_all  # noqa: E402
from models import (SRC_EXPORT, SRC_FAILED, SRC_INDEX, SRC_PARTIAL,
                    SRC_READABLE, SourceCoverage, to_jsonable)  # noqa: E402
from sources import build_source  # noqa: E402


def load_config(path: str | None) -> dict:
    if not path:
        return {}
    config_path = Path(path)
    try:
        return json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"警告：配置读取失败，使用默认配置（{exc}）", file=sys.stderr)
        return {}


def run_pipeline(config: dict) -> dict:
    reference_dt = datetime.now(timezone.utc)
    discovered = discovery_mod.discover(config)

    by_product: dict[str, list] = {}
    all_conversations = []
    coverage: list[SourceCoverage] = []

    for d in discovered:
        convs = []
        if d.reader == "encrypted" or d.format == "encrypted":
            coverage.append(SourceCoverage(
                product=d.name, client_found=d.client_found,
                storage_found=bool(d.storage_paths), can_read=False,
                status=SRC_EXPORT, gaps="本地加密，需官方导出后用 import 读取"))
            continue
        source = build_source(d, config)
        if source is None:
            coverage.append(_coverage(d, [], SRC_FAILED, "无可用读取器"))
            continue
        try:
            convs = source.read()
        except Exception as exc:  # a whole-source failure must not abort the run
            coverage.append(_coverage(d, [], SRC_FAILED, str(exc)))
            continue
        normalize_mod.normalize_all(convs)
        understand_mod.understand_all(convs, reference_dt)
        by_product[d.name] = convs
        all_conversations.extend(convs)
        coverage.append(_coverage(d, convs, _status_for(d, convs)))

    # Global work-nature classification needs every conversation, so it runs
    # after all sources are collected and before goals are aggregated.
    classify_mod.classify_all(all_conversations)
    threads = aggregate(all_conversations)
    user_corrections = corrections_mod.load(config.get("corrections_path"))
    corrections_mod.apply_to_threads(threads, user_corrections)
    assessments = infer_all(threads, all_conversations)
    recommendations = recommend_mod.build(
        assessments, all_conversations, user_corrections)
    markdown = report_mod.render(
        assessments, recommendations, coverage, all_conversations)
    return {
        "coverage": coverage,
        "conversations": all_conversations,
        "threads": threads,
        "assessments": assessments,
        "recommendations": recommendations,
        "markdown": markdown,
    }


def _status_for(d, convs) -> str:
    if d.reader == "editor":
        return SRC_INDEX
    if any("仅存元数据" in n for c in convs for n in c.notes):
        return SRC_PARTIAL
    return SRC_READABLE


def _coverage(d, convs, status: str, gaps: str = "") -> SourceCoverage:
    dated = [c for c in convs if c.last_active or c.started_at]
    starts = [c.started_at for c in dated if c.started_at]
    ends = [c.last_active for c in dated if c.last_active]
    return SourceCoverage(
        product=d.name, client_found=d.client_found,
        storage_found=bool(d.storage_paths),
        can_read=status in (SRC_READABLE, SRC_PARTIAL),
        conversation_count=len([c for c in convs if c.messages]),
        first_date=min(starts) if starts else None,
        last_date=max(ends) if ends else None,
        status=status, gaps=gaps)


def cmd_scan(args) -> int:
    config = load_config(args.config)
    if args.extra_root:
        config.setdefault("extra_sources", []).append(
            {"name": "custom", "paths": args.extra_root})
    result = run_pipeline(config)
    if args.json:
        _write_json(args.json, result)
    if args.md:
        md_path = Path(args.md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(result["markdown"], encoding="utf-8")
        if not args.quiet:
            print(f"Markdown 报告已写入：{md_path}")
    if not args.json and not args.md:
        sys.stdout.write(result["markdown"])
    return 0


def _write_json(path: str, result: dict) -> None:
    json_path = Path(path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {k: v for k, v in result.items() if k != "markdown"}
    json_path.write_text(
        json.dumps(to_jsonable(payload), ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"JSON 快照已写入：{json_path}")


def cmd_brief(args) -> int:
    config = load_config(args.config)
    if args.extra_root:
        config.setdefault("extra_sources", []).append(
            {"name": "custom", "paths": args.extra_root})
    result = run_pipeline(config)
    briefs = briefing_mod.build_brief(
        result["threads"], result["conversations"],
        only_durable=not args.all_kinds)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(briefs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"证据包已写入：{out_path}（{len(briefs)} 个目标）")
    return 0


def cmd_doctor(args) -> int:
    config = load_config(args.config)
    discovered = discovery_mod.discover(config)
    print(f"{'产品':<16}{'格式':<10}{'状态':<16}存储路径")
    print("-" * 80)
    for d in discovered:
        state = "需导出" if d.reader == "encrypted" else (
            "仅索引" if d.reader == "editor" else "可读取")
        first = d.storage_paths[0] if d.storage_paths else "-"
        print(f"{d.name:<16}{d.format:<10}{state:<16}{first}")
    return 0


def cmd_import(args) -> int:
    try:
        conversations = importer.import_path(args.file, product=args.product)
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        print(f"导入失败，请检查文件路径、权限和压缩包格式（{type(exc).__name__}）。", file=sys.stderr)
        return 1
    if not conversations:
        print("未读到有效会话，已保留原有快照。", file=sys.stderr)
        return 1
    normalize_mod.normalize_all(conversations)
    understand_mod.understand_all(conversations)
    classify_mod.classify_all(conversations)
    out_path = Path(args.out) if args.out else Path("imported_snapshot.json")
    if out_path.resolve() == Path(args.file).resolve():
        print("输出路径不能与输入文件相同。", file=sys.stderr)
        return 1
    _write_json(str(out_path), {
        "conversations": conversations, "coverage": [],
        "threads": [], "assessments": [], "recommendations": []})
    print(f"导入 {len(conversations)} 个会话 -> {out_path}")
    return 0


def cmd_correct(args) -> int:
    correction = corrections_mod.add(
        args.type, args.target, args.note or "",
        path=args.corrections_file)
    print(f"已保存更正：{correction.type} -> {correction.target}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="个人行动教练 · 发现本地对话、复盘目标并整理行动建议")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="扫描并生成个人行动报告")
    scan.add_argument("--config")
    scan.add_argument("--json", help="JSON 快照输出路径")
    scan.add_argument("--md", help="Markdown 报告输出路径")
    scan.add_argument("--extra-root", action="append", help="额外扫描目录")
    scan.add_argument("--quiet", action="store_true")
    scan.set_defaults(func=cmd_scan)

    brief = sub.add_parser("brief", help="导出语义评估证据包")
    brief.add_argument("--config")
    brief.add_argument("--out", default="evidence_brief.json")
    brief.add_argument("--extra-root", action="append")
    brief.add_argument("--all-kinds", action="store_true",
                       help="包含 gig/unknown，默认仅 durable")
    brief.set_defaults(func=cmd_brief)

    doctor = sub.add_parser("doctor", help="查看来源发现与可读状态")
    doctor.add_argument("--config")
    doctor.set_defaults(func=cmd_doctor)

    imp = sub.add_parser("import", help="导入官方导出文件")
    imp.add_argument("file", help="导出的 JSON/JSONL/zip 文件或目录")
    imp.add_argument("--product", default="generic")
    imp.add_argument("--out")
    imp.add_argument("--config")
    imp.set_defaults(func=cmd_import)

    corr = sub.add_parser("correct", help="保存你的更正")
    corr.add_argument("type", choices=["completed", "unrelated",
                                       "not_important", "custom",
                                       "mark_gig", "mark_durable"])
    corr.add_argument("target")
    corr.add_argument("--note", default="")
    corr.add_argument("--corrections-file")
    corr.set_defaults(func=cmd_correct)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
