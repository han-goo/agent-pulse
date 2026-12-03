#!/usr/bin/env python3
"""Agent Pulse — scan local AI coding agents and produce prioritized work items.

Usage:
    python agent_pulse.py scan [--config FILE] [--json OUT] [--md OUT]
                               [--days N] [--roots DIR ...]
    python agent_pulse.py doctor [--config FILE]

Only the Python standard library is required.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

# Allow running both as ``python agent_pulse.py`` and ``python -m``.
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from adapters import build_adapters  # noqa: E402
from adapters.base import expand_path  # noqa: E402
from prioritize import run_priority  # noqa: E402
from report import render_json, render_markdown  # noqa: E402

DEFAULT_CONFIG = {
    "lookback_days": 14,
    "roots": [],
    "adapters": {},
    "extra_sources": [],
    "git": {"enabled": True, "max_depth": 3},
}


def load_config(path: str | None) -> dict:
    config = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    config_path = Path(path) if path else SCRIPT_DIR.parent / "assets" / "config.json"
    if config_path.is_file():
        try:
            user_config = json.loads(
                config_path.read_text(encoding="utf-8")
            )
            if isinstance(user_config, dict):
                config.update(user_config)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"警告：配置文件读取失败，使用默认配置（{exc}）", file=sys.stderr)
    config["roots"] = [str(expand_path(p)) for p in config.get("roots", [])]
    return config


def prepare_runtime(config: dict, days: int | None, roots: list[str]) -> dict:
    if days is not None:
        config["lookback_days"] = days
    if roots:
        config["roots"].extend(str(expand_path(r)) for r in roots)
    lookback = float(config.get("lookback_days", 14))
    config["_cutoff_ts"] = time.time() - lookback * 86400
    config["max_depth"] = int(config.get("git", {}).get("max_depth", 3))
    return config


def run_scan(config: dict) -> dict:
    adapters = build_adapters(config)
    git_enabled = config.get("git", {}).get("enabled", True)

    snapshots = []
    cwd_hints: set[str] = set()
    git_adapter = None
    for adapter in adapters:
        if adapter.name == "git":
            git_adapter = adapter
            continue
        snapshot = adapter.scan()
        snapshots.append(snapshot)
        for session in snapshot.sessions:
            if session.cwd:
                cwd_hints.add(session.cwd)

    if git_enabled and git_adapter is not None:
        git_adapter.config["cwd_hints"] = sorted(cwd_hints)
        snapshots.append(git_adapter.scan())

    return run_priority(
        snapshots,
        user_profile=config.get("user_profile"),
        weighting=config.get("weighting"),
    )


def cmd_scan(args: argparse.Namespace) -> int:
    config = prepare_runtime(load_config(args.config), args.days, args.roots)
    result = run_scan(config)
    if args.json:
        json_path = expand_path(args.json)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(render_json(result), encoding="utf-8")
        if not args.quiet:
            print(f"JSON 结果已写入：{json_path}")
    if args.md:
        md_path = expand_path(args.md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_markdown(result), encoding="utf-8")
        if not args.quiet:
            print(f"Markdown 报告已写入：{md_path}")
    if not args.json and not args.md:
        sys.stdout.write(render_markdown(result))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    config = prepare_runtime(load_config(args.config), None, [])
    adapters = build_adapters(config)
    print(f"{'数据源':<14}{'状态':<10}路径")
    print("-" * 72)
    for adapter in adapters:
        paths = adapter.resolve_paths()
        status = "可用" if paths else "未发现"
        print(f"{adapter.name:<14}{status:<10}{paths[0] if paths else '-'}")
        for extra in paths[1:]:
            print(f"{'':<24}{extra}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Agent Pulse 扫描器")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="扫描所有 agent 并生成优先级结果")
    scan.add_argument("--config", help="配置文件路径")
    scan.add_argument("--json", help="JSON 输出路径")
    scan.add_argument("--md", help="Markdown 报告输出路径")
    scan.add_argument("--days", type=int, help="回溯天数（覆盖配置）")
    scan.add_argument("--roots", nargs="+", help="额外的项目根目录")
    scan.add_argument("--quiet", action="store_true", help="仅写文件，不打印路径")
    scan.set_defaults(func=cmd_scan)

    doctor = sub.add_parser("doctor", help="列出各数据源的探测状态")
    doctor.add_argument("--config", help="配置文件路径")
    doctor.set_defaults(func=cmd_doctor)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
