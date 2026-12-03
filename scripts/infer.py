"""Importance and blocker inference.

Each goal thread is scored from signals that explain why it matters (multi-agent
handoff, returning on separate days, an open blocker, existing outputs,
undecided choices, explicit emphasis). Facts are kept apart from inferences and
the per-conversation weight (one-shot/stale decay) is applied so a single
stale question never outranks a real goal.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from models import (WORK_DURABLE, WORK_GIG, Conversation, GoalThread)

# A piecework/one-off deliverable is scored down even when it has outputs, so it
# never outranks a compounding goal; a reused asset earns a small growth bonus.
GIG_FACTOR = 0.15
DURABLE_REUSE_BONUS = 8


@dataclass
class Assessment:
    thread: GoalThread
    importance: float
    stage: str            # near_delivery | blocked | deciding | exploring | abandoned
    signals: list[str] = field(default_factory=list)
    inferences: list[str] = field(default_factory=list)


def infer_all(threads: list[GoalThread],
              conversations: list[Conversation]) -> list[Assessment]:
    by_id = {c.id: c for c in conversations}
    return sorted(
        [_assess(thread, by_id) for thread in threads],
        key=lambda a: a.importance, reverse=True)


def _assess(thread: GoalThread, by_id: dict) -> Assessment:
    convs = [by_id[cid] for cid in thread.conversation_ids if cid in by_id]
    sources = {c.source for c in convs}
    dates = {c.started_at[:10] for c in convs if c.started_at}
    avg_weight = (sum(c.weight for c in convs) / len(convs)) if convs else 1.0
    one_shots = sum(1 for c in convs if c.one_shot)

    score = 0.0
    signals: list[str] = []
    if len(sources) >= 2:
        score += 20
        signals.append(f"跨 {len(sources)} 个 Agent 接力：{', '.join(sorted(sources))}")
    if len(dates) >= 2:
        score += 15
        signals.append(f"在 {len(dates)} 个不同日期主动捡起")
    if thread.repeated_blocker or any(c.insight.blocker for c in convs):
        score += 18
        signals.append("存在尚未跨过的卡点")
    output_count = sum(len(c.insight.outputs) for c in convs)
    if output_count:
        score += 15
        signals.append(f"已有 {output_count} 项产出，距交付更近")
    open_count = sum(len(c.insight.open_decisions) for c in convs)
    if open_count:
        score += 10
        signals.append(f"{open_count} 个仍未做出的决定")
    emphasis_count = sum(len(c.insight.emphasis) for c in convs)
    if emphasis_count:
        score += 10
        signals.append(f"{emphasis_count} 次明确强调或纠正助手")

    score = score * avg_weight
    if thread.work_kind == WORK_GIG:
        score *= GIG_FACTOR
        signals.append("一次性计件/问答交付，已降权且不进持续行动清单")
    elif thread.work_kind == WORK_DURABLE:
        reuse_count = sum(1 for c in convs
                          for s in c.durable_signals
                          if s.startswith("复用资产"))
        bonus = min(DURABLE_REUSE_BONUS, 2 * reuse_count)
        score += bonus
        if reuse_count:
            signals.append(f"可复用资产被跨会话推进（+{bonus}）")
    score = min(100.0, score)
    stage = _stage(thread, output_count, open_count)
    inferences = _inferences(stage, one_shots, convs)
    return Assessment(thread, round(score, 1), stage, signals, inferences)


def _stage(thread, output_count, open_count) -> str:
    if thread.status == "cancelled":
        return "abandoned"
    if thread.status == "stalled":
        return "blocked"
    if open_count and not output_count:
        return "deciding"
    if output_count and thread.status in ("active", "delivered"):
        return "near_delivery"
    return "exploring"


def _inferences(stage, one_shots, convs) -> list[str]:
    out: list[str] = []
    if stage == "blocked":
        out.append("推断：当前最缺的是一次针对卡点的具体验证或决定，而非更多方案"
                   "（若卡点其实已解决，该结论应被推翻）")
    elif stage == "deciding":
        out.append("推断：可能缺少明确的选择标准；若你已有标准只是未执行，则不成立")
    elif stage == "near_delivery":
        out.append("推断：再完成一次验证或收尾即可交付，而非重新开工")
    if one_shots:
        out.append(f"其中 {one_shots} 个会话被判定为一次性问答，已降权")
    return out
