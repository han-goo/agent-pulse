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
                    Conversation, Message, UserProfile)
from normalize import effective_messages, tool_events

# Looks like a project/file/code reference rather than a generic question.
PROJECT_HINT = re.compile(r"[\\/][\w .\-]+|[\w\-]+\.(py|js|ts|md|json|docx|xlsx|pdf|cpp|c|h|java|go|rs)|```|def |class |function ")
# A concrete file/code artifact. Bare slashes (model ids, URLs) are excluded so
# an identity answer quoting "vendor/model-name" is not mistaken for project work.
REAL_DELIVERABLE = re.compile(
    r"[\w\-]+\.(py|js|ts|md|json|docx|xlsx|pdf|cpp|c|h|java|go|rs)|"
    r"```|def |class |function ", re.I)
# Questions about the AI itself (identity/version) are never a user life goal.
IDENTITY_QUERY = re.compile(
    r"你是什么大模型|你是什么模型|你是哪个模型|你是谁|你是[0-9]|"
    r"模型身份|模型版本|什么大模型|询问.{0,6}身份|哪个版本|"
    r"what model|who are you|which model", re.I)
# Infrastructure/streaming failures rather than the user's own work blocker.
PLATFORM_ERROR = re.compile(
    r"quota exceeded|rate limit|media type|stream error|data-error|"
    r"application/octet|network error|bad gateway|timed out|timeout|"
    r"\b50[023]\b|connection (reset|refused|aborted)", re.I)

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
DECISION_MARKERS = ("还是", "哪个", "要不要", "是否", "选哪", "怎么选",
                    "如何选", "哪一个", "哪种")


def _ev(message: Message, limit: int = 240) -> Evidence:
    return Evidence(text=message.text[:limit], ref=message.ref, ts=message.ts)


def _contains(text: str, markers: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(m in low for m in markers)


def _is_promise(text: str) -> bool:
    head = text[:40].lower()
    return _contains(head, PROMISE_MARKERS) and not _contains(text, OUTPUT_MARKERS)


TITLE_LIMIT = 26
# Leading lines that describe attachments or templates, not the real request.
_NOISE_PREFIX = ("#", "file", "image attachment", "distinguish")
# Explicit "my topic/title is: ..." declarations; the full name after the
# colon is captured so the opening self-introduction is not mistaken for the
# task. Stops at any sentence punctuation or newline.
TOPIC_RE = re.compile(
    r'(?:硕士|博士|研究)?(?:课题|题目|主题|项目名称?)\s*[是为：:]+\s*'
    r'([^\n，。；,;？?！!]{4,60})')


def extract_topic(user: list[Message]) -> str:
    """Recover the full real task name declared in the user messages."""
    for m in user:
        hit = TOPIC_RE.search(m.text or "")
        if not hit:
            continue
        topic = hit.group(1).strip().lstrip("：:").strip("\"'“”‘’")
        if len(topic) >= 4:
            return topic
    return ""


def derive_title(text: str) -> str:
    """Reduce a long raw prompt (or short title) to a concise goal name."""
    raw = text or ""
    if "My request:" in raw:
        raw = raw.split("My request:", 1)[1]
    lines = []
    for ln in raw.splitlines():
        s = ln.strip().rstrip("\\").strip()
        if not s or s.lower().startswith(_NOISE_PREFIX):
            continue
        lines.append(s)
    base = " ".join(lines) if lines else " ".join(raw.split())
    base = re.sub(r"\s+", " ", base.replace("\\", " ")).strip(" ，。；,;")
    if not base or len(base) < 2 or base.isdigit():
        return "未命名目标"
    if len(base) > TITLE_LIMIT:
        base = base[:TITLE_LIMIT].rstrip(" ，。；,;") + "…"
    return base


def _is_query_only(conv: Conversation, user: list[Message], tools: list) -> bool:
    """A closed Q&A: one bare turn with no tool/output/decision/project clue."""
    if len(user) != 1 or tools:
        return False
    ins = conv.insight
    real_blocker = [b for b in ins.blocker if not PLATFORM_ERROR.search(b.text)]
    if ins.outputs or ins.emphasis or ins.open_decisions or real_blocker:
        return False
    if conv.cwd or PROJECT_HINT.search(user[0].text):
        return False
    return True


def _is_identity_chat(user: list[Message]) -> bool:
    """A question purely about the AI's own identity/version, not a life goal."""
    if not user:
        return False
    text = " ".join(m.text for m in user)
    if not IDENTITY_QUERY.search(text):
        return False
    # A real file/code artifact means the conversation also carries actual work.
    return not bool(REAL_DELIVERABLE.search(text))


def understand(conv: Conversation, reference_dt: datetime | None = None,
               profile: UserProfile | None = None) -> Conversation:
    profile = profile or UserProfile()
    effective = effective_messages(conv)
    tools = tool_events(conv)
    user = [m for m in effective if m.role == ROLE_USER]
    assistant = [m for m in effective if m.role == ROLE_ASSISTANT]
    conv.topic = extract_topic(user)

    intent: list[Evidence] = [_ev(user[0])] if user else []

    emphasis = [_ev(m) for m in user
                if _contains(m.text, EMPHASIS_MARKERS)]

    attempts = [_ev(m) for m in tools
                if m.kind in (KIND_TOOL_CALL, KIND_TOOL_RESULT)]
    attempts += [_ev(m) for m in user
                 if _contains(m.text, ("尝试", "试过", "重试", "我已经", "tried"))]

    outputs = []
    for m in assistant:
        if m.kind == KIND_ERROR or _is_promise(m.text):
            continue
        if _contains(m.text, STRONG_DELIVERY):
            outputs.append(_ev(m))
        elif _contains(m.text, OUTPUT_MARKERS) and len(m.text.strip()) > 30:
            outputs.append(_ev(m))
    if not outputs and assistant:
        # A substantial final assistant answer is treated as a candidate output.
        last = assistant[-1]
        if (last.kind != KIND_ERROR and len(last.text) > 200
                and not _is_promise(last.text)):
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

    conv.title = derive_title(conv.title or (user[0].text if user else ""))
    reference_dt = reference_dt or datetime.now(timezone.utc)
    conv.stale_days = _stale_days(conv, reference_dt)
    conv.meta_identity = _is_identity_chat(user)
    conv.query_only = conv.meta_identity or _is_query_only(conv, user, tools)
    conv.one_shot = (conv.query_only
                     and conv.stale_days >= profile.one_shot_stale_days)
    conv.weight = _recency_weight(conv.stale_days)
    if conv.one_shot:
        conv.weight = min(conv.weight, profile.one_shot_weight)
    return conv


def _stale_days(conv: Conversation, reference_dt: datetime) -> int:
    last_dt = iso_to_dt(conv.last_active) or iso_to_dt(conv.started_at)
    if last_dt is None:
        return 0
    return max(0, (reference_dt - last_dt).days)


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
                   reference_dt: datetime | None = None,
                   profile: UserProfile | None = None) -> list[Conversation]:
    reference_dt = reference_dt or datetime.now(timezone.utc)
    profile = profile or UserProfile()
    return [understand(c, reference_dt, profile) for c in conversations]
