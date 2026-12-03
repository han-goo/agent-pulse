"""Unified data models for the Agent Pulse pipeline.

The whole pipeline speaks these dataclasses so product-specific parsing stays
at the edge (``sources``) and the reasoning layers never touch raw vendor
formats. Only the Python standard library is used.
"""
from __future__ import annotations

import dataclasses
from dataclasses import asdict, dataclass, field
from typing import Any

# Message roles ----------------------------------------------------------------
ROLE_USER = "user"
ROLE_ASSISTANT = "assistant"
ROLE_TOOL = "tool"
ROLE_SYSTEM = "system"
ROLE_SUBAGENT = "subagent"

# Message kinds ----------------------------------------------------------------
KIND_TEXT = "text"
KIND_ERROR = "error"
KIND_TOOL_CALL = "tool_call"
KIND_TOOL_RESULT = "tool_result"
KIND_ENV = "env_context"
KIND_THOUGHT = "thought"

# Conversation coverage --------------------------------------------------------
COVERAGE_FULL = "full"
COVERAGE_PARTIAL = "partial"
COVERAGE_INDEX = "index_only"

# Source status labels ---------------------------------------------------------
SRC_READABLE = "readable"
SRC_PARTIAL = "partial"
SRC_INDEX = "index_only"
SRC_EXPORT = "export_required"
SRC_NOT_FOUND = "not_found"
SRC_FAILED = "failed"

# Work nature: how an effort pays off ------------------------------------------
# gig      one effort -> one deliverable, closed and not reused (e.g. AI scoring)
# durable  one effort -> repeated deliverables / compounding personal growth
# unknown  not enough evidence either way; never forced into a bucket
WORK_GIG = "gig"
WORK_DURABLE = "durable"
WORK_UNKNOWN = "unknown"


@dataclass
class Message:
    id: str
    source: str
    conversation_id: str
    role: str
    text: str = ""
    ts: str | None = None
    seq: int = 0
    kind: str = KIND_TEXT
    tool_name: str = ""
    ref: str = ""            # file + line / native id, lets the user verify
    is_injected: bool = False


@dataclass
class Evidence:
    """A single piece of evidence inside a conversation insight."""
    text: str
    ref: str = ""
    ts: str | None = None


@dataclass
class Insight:
    """The six things we try to recover, each backed by verifiable evidence."""
    initial_intent: list[Evidence] = field(default_factory=list)
    emphasis: list[Evidence] = field(default_factory=list)
    attempts: list[Evidence] = field(default_factory=list)
    outputs: list[Evidence] = field(default_factory=list)
    blocker: list[Evidence] = field(default_factory=list)
    open_decisions: list[Evidence] = field(default_factory=list)


@dataclass
class Conversation:
    id: str
    source: str
    title: str = ""
    topic: str = ""        # full real task/topic name recovered from the body
    cwd: str | None = None
    started_at: str | None = None
    last_active: str | None = None
    messages: list[Message] = field(default_factory=list)
    coverage: str = COVERAGE_FULL
    status: str = "unknown"   # active | delivered | cancelled | stalled | unknown
    insight: Insight = field(default_factory=Insight)
    notes: list[str] = field(default_factory=list)
    one_shot: bool = False    # stale single-turn query, down-weighted
    query_only: bool = False  # closed Q&A with nothing left to advance
    meta_identity: bool = False  # question about the AI itself, not a life goal
    stale_days: int = 0       # days between last activity and the run date
    weight: float = 1.0       # importance multiplier; one-shots and stale chats decay
    work_kind: str = WORK_UNKNOWN   # gig | durable | unknown
    gig_signals: list[str] = field(default_factory=list)
    durable_signals: list[str] = field(default_factory=list)


@dataclass
class TimelineEvent:
    date: str
    source: str
    event: str
    ref: str = ""


@dataclass
class GoalThread:
    """One user goal/deliverable stitched together across agents."""
    id: str
    title: str
    topic: str = ""        # unified full task name across member conversations
    timeline: list[TimelineEvent] = field(default_factory=list)
    conversation_ids: list[str] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    status: str = "active"      # active | delivered | cancelled | stalled | unknown
    repeated_blocker: str = ""
    confidence: float = 0.0
    merge_notes: list[str] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)
    inferences: list[str] = field(default_factory=list)
    work_kind: str = WORK_UNKNOWN   # rolled up from member conversations


@dataclass
class Recommendation:
    rank: int
    action: str
    evidence: list[str] = field(default_factory=list)
    rationale: str = ""
    first_step: str = ""
    done_when: str = ""
    is_inference: bool = False
    score: float = 0.0


@dataclass
class SourceCoverage:
    product: str
    client_found: bool = False
    storage_found: bool = False
    can_read: bool = False
    conversation_count: int = 0
    first_date: str | None = None
    last_date: str | None = None
    status: str = SRC_NOT_FOUND
    gaps: str = ""


@dataclass
class Correction:
    id: str
    type: str                   # completed | unrelated | not_important | custom
    target: str
    note: str = ""
    ts: str = ""


@dataclass
class UserProfile:
    """Who the person is — only dimensions that change the coaching logic.

    No private data is hard-coded. A local profile.json (never pushed) can
    override the defaults, and ``parallel_workload`` tunes how aggressively a
    stale single turn is treated as a one-off query rather than a real goal.
    """
    roles: list[str] = field(default_factory=list)
    parallel_workload: str = "medium"        # low | medium | high
    one_shot_stale_days: int = 30
    one_shot_weight: float = 0.3
    notes: str = ""


def to_jsonable(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj):
        return {k: to_jsonable(v) for k, v in asdict(obj).items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, dict):
        return {k: to_jsonable(v) for k, v in obj.items()}
    return obj
