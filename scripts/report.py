"""Markdown report rendering for Agent Pulse anti-stagnation results."""
from __future__ import annotations

from typing import Any

from adapters.base import to_jsonable


def _fmt_tokens(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 1000:
        return f"{value / 1000:.1f}K"
    return str(value)


def render_markdown(result: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Agent Pulse 反躺平扫描报告")
    lines.append("")
    lines.append(f"生成时间：{result['generated_at']}（UTC）")
    lines.append("")

    profile = result.get("user_profile") or {}
    if profile:
        def _profile_value(value: Any) -> str:
            if isinstance(value, (list, tuple)):
                return "、".join(str(v) for v in value)
            return str(value)
        profile_bits = [
            f"{key}: {_profile_value(value)}"
            for key, value in profile.items() if value
        ]
        if profile_bits:
            lines.append(f"用户档案：{'；'.join(profile_bits)}")
            lines.append("")

    mainline = result.get("mainline") or {}
    if mainline:
        lines.append(
            "## 主线判断："
            f"{mainline.get('identity_label', '未知')}"
            + (f"（{mainline['stage']}）" if mainline.get("stage") else "")
        )
        lines.append("")
        basis = "显式档案" if mainline.get("source") == "profile" else "本地证据"
        lines.append(f"- 推断置信度：{mainline.get('confidence')}，依据：{basis}")
        if mainline.get("mainline_domains"):
            lines.append(f"- 主线领域：{'、'.join(mainline['mainline_domains'])}")
        if mainline.get("explicit_goals"):
            lines.append(f"- 显式目标：{'、'.join(mainline['explicit_goals'])}")
        summary = result.get("mainline_summary") or {}
        if summary:
            lines.append(
                f"- 信号构成：主线 {summary.get('mainline_signal_count')} 个"
                f" / 非主线 {summary.get('secondary_signal_count')} 个"
            )
        lines.append("")

    snapshots = result["snapshots"]
    available = [s for s in snapshots if s.available]
    total_sessions = sum(len(s.sessions) for s in snapshots)
    total_tokens = {
        "input": sum(s.tokens.input for s in snapshots),
        "output": sum(s.tokens.output for s in snapshots),
        "cache_read": sum(s.tokens.cache_read for s in snapshots),
        "cache_write": sum(s.tokens.cache_write for s in snapshots),
    }
    token_total = sum(total_tokens.values())

    lines.append("## 概览")
    lines.append("")
    lines.append(f"- 可用数据源：{len(available)} 个（"
                 f"{', '.join(s.source for s in available) or '无'}）")
    lines.append(f"- 搁置事项/会话：{total_sessions}")
    lines.append(f"- 证据信号：{len(result['ranked_signals'])}")
    if token_total:
        lines.append(
            f"- 历史活动 Token：{_fmt_tokens(token_total)}"
            f"（输入 {_fmt_tokens(total_tokens['input'])}，"
            f"输出 {_fmt_tokens(total_tokens['output'])}，"
            f"缓存读 {_fmt_tokens(total_tokens['cache_read'])}，"
            f"缓存写 {_fmt_tokens(total_tokens['cache_write'])}）"
        )
    tier_counts = result["tier_counts"]
    lines.append(
        f"- 优先级分布：P0 {tier_counts['P0']} / P1 {tier_counts['P1']} "
        f"/ P2 {tier_counts['P2']} / P3 {tier_counts['P3']}"
    )
    for snapshot in snapshots:
        if snapshot.error:
            lines.append(f"- ⚠️ 数据源 {snapshot.source} 解析异常：{snapshot.error}")
    lines.append("")

    lines.append("## 证据信号（按优先级排序）")
    lines.append("")
    if result["ranked_signals"]:
        lines.append("| 级别 | 分数 | 对齐 | 领域 | 类型 | 标题 | 最近活跃 |")
        lines.append("|---|---|---|---|---|---|---|")
        for signal in result["ranked_signals"]:
            tier = signal.factors.get("priority_tier", "P3")
            domain = signal.factors.get("domain", "")
            alignment = signal.factors.get("alignment", 1.0)
            mark = "" if signal.factors.get("is_mainline") else "（非主线）"
            last_active = (signal.last_active or "")[:16]
            title = (signal.title + mark).replace("|", "\\|")
            lines.append(
                f"| {tier} | {signal.raw_score} | {alignment} "
                f"| {domain} | {signal.kind} | {title} | {last_active} |"
            )
    else:
        lines.append("未检测到证据信号。")
    lines.append("")

    lines.append("## 生活领域视图")
    lines.append("")
    if result["domain_groups"]:
        for group in result["domain_groups"]:
            lines.append(
                f"### {group['domain']}（最高 {group['top_score']} 分，"
                f"{group['signal_count']} 个信号）"
            )
            lines.append("")
            for signal in group["signals"]:
                tier = signal.factors.get("priority_tier", "P3")
                lines.append(
                    f"- [{tier}] **{signal.title}**"
                    + (f" — {signal.detail}" if signal.detail else "")
                )
            lines.append("")
    else:
        lines.append("无领域信号。")
        lines.append("")

    lines.append("## 搁置事项清单")
    lines.append("")
    for snapshot in snapshots:
        if not snapshot.sessions:
            continue
        lines.append(f"### {snapshot.source}")
        lines.append("")
        for session in snapshot.sessions:
            lines.append(
                f"- `{session.status}` {session.title or session.id}"
                f"（{session.last_active or '时间未知'}）"
            )
        lines.append("")

    return "\n".join(lines)


def render_json(result: dict[str, Any]) -> str:
    import json
    return json.dumps(to_jsonable(result), ensure_ascii=False, indent=2)
