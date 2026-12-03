"""Conversation understanding: recover the six things that matter.

For every conversation we extract evidence for:
initial intent, explicit emphasis, attempts, outputs, the last real blocker,
and undecided questions. Ordering is respected: an error followed by a later
success is treated as recovered, an assistant saying "I'll do it" is a promise
not an output, and the final message alone never decides completion.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from core import iso_to_dt
from models import (Evidence, Insight, KIND_ERROR, KIND_TOOL_CALL,
                    KIND_TOOL_RESULT, ROLE_ASSISTANT, ROLE_USER,
                    Conversation, Message)
from normalize import effective_messages, tool_events

# A single turn that has sat untouched for this long is treated as a one-off.
STALE_DAYS = 30
ONE_SHOT_WEIGHT = 0.3
# Looks like a project/file/code reference rather than a generic question.
PROJECT_HINT = re.compile(r"[\\/][\w .\-]+|[\w\-]+\.(py|js|ts|md|json|docx|xlsx|pdf|cpp|c|h|java|go|rs)|```|def |class |function ")

EMPHASIS_MARKERS = (
    "必须", "一定要", "不要", "不能", "注意", "要求", "约束", "记住",
    "务必", "纠正", "不对", "不是", "应该是", "重新", "严格", "确保",
)
PROMISE_MARKERS = ("我来", "我会", "让我", "我将", "我这就", "i'll", "i will",
                   "let me", "i'm going to")
OUTPUT_MARKERS = (
    "已完成", "完成了", "创建了", "已生成", "生成了", "保存到", "成功",
    "下面是", "这是", "最终", "已经", "done", "created", "saved",
)
# Strong delivery phrases are sufficient on their own, even for short answers.
STRONG_DELIVERY = ("已完成", "完成了", "已生成", "保存到", "成功",
                   "done", "created", "saved")
CANCEL_MARKERS = ("取消", "不用了", "算了", "放弃", "先不", "不需要了",
                  "cancel", "never mind", "abort")
BLOCKER_MARKERS = ("报错", "失败", "无法", "不能", "卡住", "错误", "异常",
                   "error", "failed", "cannot", "unable")
DECISION_MARKERS = ("还是", "哪个", "要不要", "是否", "选哪", "怎么选", "？", "?")


def _ev(message: Message, limit: int = 240) -> Evidence:
    return Evidence(text=message.text[:limit], ref=message.ref, ts=message.ts)


def _contains(text: str, markers: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(m in low for m in markers)


def _is_promise(text: str) -> bool:
    head = text[:40].lower()
    return _contains(head, PROMISE_MARKERS) and not _contains(text, OUTPUT_MARKERS)


def understand(conv: Conversation, reference_dt: datetime | None = None) -> Conversation:
    effective = effective_messages(conv)
    tools = tool_events(conv)
    user = [m for m in effective if m.role == ROLE_USER]
    assistant = [m for m in effective if m.role == ROLE_ASSISTANT]

    intent: list[Evidence] = [_ev(user[0])] if user else []

    emphasis = [_ev(m) for m in user
                if _contains(m.text, EMPHASIS_MARKERS)]

    attempts = [_ev(m) for m in tools
                if m.kind in (KIND_TOOL_CALL, KIND_TOOL_RESULT)]
    attempts += [_ev(m) for m in user
                 if _contains(m.text, ("尝试", "试过", "重试", "我已经", "tried"))]

    outputs = []
    for m in assistant:
        if _is_promise(m.text):
            continue
        if _contains(m.text, STRONG_DELIVERY):
            outputs.append(_ev(m))
        elif _contains(m.text, OUTPUT_MARKERS) and len(m.text.strip()) > 30:
            outputs.append(_ev(m))
    if not outputs and assistant:
        # A substantial final assistant answer is treated as a candidate output.
        last = assistant[-1]
        if len(last.text) > 200 and not _is_promise(last.text):
            outputs.append(_ev(last))

    # Explicit error events and user-reported problems count; an assistant
    # delivery that merely mentions a fixed error must not become a blocker.
    errors = [m for m in effective
              if m.kind == KIND_ERROR
              or (m.role == ROLE_USER
                  and _contains(m.text, BLOCKER_MARKERS))]
    last_output_ts = outputs[-1].ts if outputs else None
    blocker = []
    for m in errors:
        if last_output_ts and m.ts and m.ts < last_output_ts:
            continue  # recovered before the latest output
        blocker.append(_ev(m))
    blocker = blocker[-1:]

    open_decisions = []
    for m in user:
        if _contains(m.text, DECISION_MARKERS):
            later = [a for a in assistant if a.ts and m.ts and a.ts > m.ts]
            if not later:
                open_decisions.append(_ev(m))

    cancelled = any(_contains(m.text, CANCEL_MARKERS) for m in user)
    conv.insight = Insight(
        initial_intent=intent, emphasis=emphasis, attempts=attempts,
        outputs=outputs, blocker=blocker, open_decisions=open_decisions)
    conv.status = _decide_status(conv, cancelled, blocker, outputs, open_decisions)

    reference_dt = reference_dt or datetime.now(timezone.utc)
    conv.stale_days = _stale_days(conv, reference_dt)
    conv.one_shot = _classify_one_shot(conv, user, tools, conv.stale_days)
    conv.weight = _recency_weight(conv.stale_days)
    if conv.one_shot:
        conv.weight = min(conv.weight, ONE_SHOT_WEIGHT)
    return conv


def _stale_days(conv: Conversation, reference_dt: datetime) -> int:
    last_dt = iso_to_dt(conv.last_active) or iso_to_dt(conv.started_at)
    if last_dt is None:
        return 0
    return max(0, (reference_dt - last_dt).days)


def _classify_one_shot(conv: Conversation, user, tools, stale: int) -> bool:
    # A deep multi-project user's real goals carry tools, outputs, emphasis or
    # decisions; a single bare turn left untouched is most likely a one-off query.
    if len(user) != 1 or stale < STALE_DAYS:
        return False
    if tools or conv.insight.outputs or conv.insight.emphasis or conv.insight.open_decisions:
        return False
    if conv.cwd or PROJECT_HINT.search(user[0].text):
        return False
    return True


def _recency_weight(stale: int) -> float:
    if stale <= 30:
        return 1.0
    if stale <= 90:
        return 0.8
    if stale <= 180:
        return 0.6
    return 0.4


def _decide_status(conv, cancelled, blocker, outputs, open_decisions) -> str:
    if cancelled:
        return "cancelled"
    if blocker:
        return "stalled"
    if outputs and not open_decisions:
        return "delivered"
    if outputs:
        return "active"
    return "unknown"


def understand_all(conversations: list[Conversation],
                   reference_dt: datetime | None = None) -> list[Conversation]:
    reference_dt = reference_dt or datetime.now(timezone.utc)
    return [understand(c, reference_dt) for c in conversations]
