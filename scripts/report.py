"""Render the human-readable coaching report.

The report opens with three direct answers (what you are really pushing, the
blocker worth fixing first, and the single thing to do today), then the ranked
action list, and finally a source coverage table with the analysed time window.
Evidence references sit next to the conclusions they support.
"""
from __future__ import annotations

from collections import Counter

from models import (WORK_DURABLE, WORK_GIG, Conversation, Recommendation,
                    SourceCoverage)
from infer import Assessment
from classify import _pattern

STAGE_LABELS = {
    "near_delivery": "接近交付",
    "blocked": "被卡点阻塞",
    "deciding": "等待拍板",
    "exploring": "探索中",
    "abandoned": "已放弃",
}


def render(assessments: list[Assessment],
           recommendations: list[Recommendation],
           coverage: list[SourceCoverage],
           conversations: list[Conversation]) -> str:
    window = _window(conversations)
    lines: list[str] = []
    lines.append("# Agent Pulse 个人行动报告")
    lines.append(f"\n_覆盖时段：{window}_\n")

    lines.extend(_headline(assessments, recommendations))
    lines.append("\n---\n")
    lines.append("## 行动清单（持续成长，按优先级）\n")
    lines.extend(_actions(recommendations))
    lines.append("\n---\n")
    lines.extend(_gig_section(conversations))
    lines.append("\n---\n")
    lines.append("## 来源覆盖表\n")
    lines.extend(_coverage_table(coverage))
    lines.append("\n" + _coverage_note(coverage))
    return "\n".join(lines)


def _window(conversations) -> str:
    starts = [c.started_at for c in conversations if c.started_at]
    ends = [c.last_active for c in conversations if c.last_active]
    if not starts:
        return "未发现可读取的活动"
    return f"{min(starts)[:10]} 至 {max(ends)[:10]}"


def _short(text: str, limit: int) -> str:
    s = " ".join((text or "").split())
    return s if len(s) <= limit else s[:limit].rstrip() + "…"


def _headline(assessments, recommendations) -> list[str]:
    durable = [a for a in assessments
               if a.thread.work_kind == WORK_DURABLE and a.stage != "abandoned"]
    lines = ["## 先看这三件事\n"]
    pushing = durable[:3]
    lines.append("**你最近真正在持续推进、能沉淀复用的事：**")
    if pushing:
        for a in pushing:
            lines.append(f"- {a.thread.title}（{STAGE_LABELS.get(a.stage, a.stage)}）")
    else:
        lines.append("- 本次没有读到足够证据来确认正在持续推进的可复用目标")
    blocked = next((a for a in durable if a.stage == "blocked"), None)
    lines.append("\n**最值得先解决的卡点：**")
    if blocked:
        if blocked.thread.repeated_blocker:
            lines.append(
                f"- {blocked.thread.title}：{_short(blocked.thread.repeated_blocker, 50)}")
        else:
            lines.append(f"- {blocked.thread.title}")
    else:
        lines.append("- 未发现持续目标上明确未解决的卡点")
    lines.append("\n**如果今天只做一件事：**")
    if recommendations:
        lines.append(f"- {recommendations[0].action}")
    else:
        lines.append("- 证据不足，暂不给出动作")
    return lines


def _actions(recommendations) -> list[str]:
    lines = []
    if not recommendations:
        lines.append("本次证据不足以支撑任何个性化建议。")
        return lines
    for rec in recommendations:
        tag = "（基于证据的推断）" if rec.is_inference else ""
        if rec.rank <= 3:
            lines.append(f"### {rec.rank}. {rec.action}{tag}")
            lines.append(f"- **为什么现在做：** {rec.rationale}")
            lines.append("- **证据：** " + "；".join(rec.evidence))
            lines.append(f"- **5–30 分钟入手：** {rec.first_step}")
            lines.append(f"- **完成标准：** {rec.done_when}\n")
        else:
            lines.append(f"{rec.rank}. {rec.action}{tag} —— {rec.first_step}")
    if len(recommendations) < 20:
        lines.append(f"\n_本次证据能支撑 {len(recommendations)} 条，"
                     "未为凑满 20 条降低个性化标准。_")
    return lines


def _gig_section(conversations) -> list[str]:
    gig_convs = [c for c in conversations if c.work_kind == WORK_GIG]
    if not gig_convs:
        return ["## 一次性交付\n", "本次未识别到一次性计件或闭环问答。"]
    piece = [c for c in gig_convs if not c.query_only and not c.meta_identity]
    qa = [c for c in gig_convs if c.query_only or c.meta_identity]
    lines = ["## 一次性交付（已闭环，不占行动清单）\n"]
    if piece:
        clusters = Counter(_pattern(c.title) for c in piece)
        lines.append(f"**AI 评测/标注等计件交付：{len(piece)} 个会话**，"
                     "按同构任务归并：")
        for pat, n in clusters.most_common(8):
            label = pat.replace("#", "编号").strip("-") or "未命名计件单"
            lines.append(f"- {label}：{n} 个")
        lines.append("\n这些是一次努力、一次交付，完成后不再回头，"
                     "因此不进入持续行动清单；它们的数量只反映工作量，不代表待办。")
    if qa:
        lines.append(f"\n**临时问答/身份查询：{len(qa)} 个**，已闭环、无待推进事项。")
    unknown = [c for c in conversations if c.work_kind == "unknown"]
    if unknown:
        lines.append(f"\n_另有 {len(unknown)} 个会话证据不足，暂未归类，也未纳入主清单。_")
    return lines


def _coverage_table(coverage) -> list[str]:
    lines = ["| 产品 | 状态 | 有效会话 | 最早 | 最近 | 遗漏 |",
             "| --- | --- | --- | --- | --- | --- |"]
    for src in coverage:
        lines.append(
            f"| {src.product} | {src.status} | {src.conversation_count} | "
            f"{(src.first_date or '—')[:10]} | {(src.last_date or '—')[:10]} | "
            f"{src.gaps or '—'} |")
    return lines


def _coverage_note(coverage) -> str:
    export = [s.product for s in coverage if s.status == "export_required"]
    if not export:
        return "_只有读到有意义正文的会话才计入工作内容覆盖率。_"
    return ("_以下来源本地加密，需官方导出后用导入器读取："
            f"{', '.join(export)}。详见 references/import-guide.md。_")
