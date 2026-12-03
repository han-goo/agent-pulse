"""Render the human-readable coaching report.

The report opens with three direct answers (what you are really pushing, the
blocker worth fixing first, and the single thing to do today), then the ranked
action list, and finally a source coverage table with the analysed time window.
Evidence references sit next to the conclusions they support.
"""
from __future__ import annotations

from models import (Conversation, Recommendation, SourceCoverage)
from infer import Assessment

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
    lines.append("## 行动清单（按优先级）\n")
    lines.extend(_actions(recommendations))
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
    active = [a for a in assessments if a.stage != "abandoned"]
    lines = ["## 先看这三件事\n"]
    pushing = active[:3]
    lines.append("**你最近真正在推进的事：**")
    if pushing:
        for a in pushing:
            lines.append(f"- {a.thread.title}（{STAGE_LABELS.get(a.stage, a.stage)}）")
    else:
        lines.append("- 本次没有读到足够正文来确认正在推进的目标")
    blocked = next((a for a in assessments if a.stage == "blocked"), None)
    lines.append("\n**最值得先解决的卡点：**")
    if blocked:
        if blocked.thread.repeated_blocker:
            lines.append(
                f"- {blocked.thread.title}：{_short(blocked.thread.repeated_blocker, 50)}")
        else:
            lines.append(f"- {blocked.thread.title}")
    else:
        lines.append("- 未发现明确未解决的卡点")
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
