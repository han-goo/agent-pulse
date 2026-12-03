"""Cross-agent goal aggregation.

Conversations are grouped into goal threads using concrete evidence: shared
project directories, file names/deliverables and overlapping specific terms.
Generic words such as "thesis", "project" or "resume" alone never trigger a
merge, and exact duplicates are counted once. Each thread carries a timeline
and a confidence score so weak links stay visible rather than being asserted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from core import stable_id
from classify import SEP, _norm_file
from models import (COVERAGE_INDEX, WORK_DURABLE, WORK_GIG, WORK_UNKNOWN,
                    Conversation, GoalThread, TimelineEvent)

FILE_RE = re.compile(r"[A-Za-z0-9_./\\\-]+\.[a-zA-Z0-9]{1,5}")
WORD_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{2,}|[一-鿿]{2,6}")
GENERIC_TERMS = {
    "论文", "项目", "简历", "代码", "问题", "任务", "东西", "事情", "帮我",
    "一下", "需要", "这个", "那个", "我们", "你们", "可以", "怎么", "什么",
    "code", "project", "thesis", "resume", "file", "help", "need", "want",
    "please", "thing", "issue", "task", "with", "that", "this", "have",
}


@dataclass
class _Features:
    conv_id: str
    cwd: str = ""
    paths: set = field(default_factory=set)
    files: set = field(default_factory=set)
    project: str = ""
    topic: str = ""
    title_key: str = ""
    keywords: set = field(default_factory=set)


# File names too common to identify one deliverable; ignored for merging.
GENERIC_FILES = frozenset({
    "config.json", "package.json", "package-lock.json", "readme.md",
    "workspace.json", "tsconfig.json", ".gitignore", "database.db",
    "index.js", "index.ts", "main.py", "app.py", "requirements.txt",
    "makefile", "state.vscdb", "tasks-index.sqlite", "workbuddy.db",
})


def _project_name(conv: Conversation) -> str:
    if conv.cwd:
        return re.split(r"[\\/]", conv.cwd.rstrip("/\\"))[-1].lower()
    return ""


def _norm_title(t: str) -> str:
    return re.sub(r"[\s…，。；,;]+", "", (t or "").lower())


def _specific_files(text: str) -> set:
    out = set()
    for match in FILE_RE.findall(text):
        fl = match.lower().replace("\\", "/").lstrip("./")
        if _norm_file(fl):  # unified real-file validation, same as classify
            out.add(fl)
    return out


def _features(conv: Conversation) -> _Features:
    text = " ".join([conv.title or ""]
                    + [e.text for e in conv.insight.initial_intent])
    keywords = {w.lower() for w in WORD_RE.findall(text)
                if w.lower() not in GENERIC_TERMS}
    return _Features(
        conv_id=conv.id, cwd=conv.cwd or "",
        paths={conv.cwd} if conv.cwd else set(),
        files=_specific_files(text), project=_project_name(conv),
        topic=conv.topic or "", title_key=_norm_title(conv.title),
        keywords=keywords)


def _strong_link(a: _Features, b: _Features) -> tuple[float, str]:
    """Strong evidence only: a shared specific deliverable file.

    Same cwd alone is not enough: one working directory can hold many
    distinct tasks (real-machine data shows unrelated prompts in one folder).
    """
    shared = a.files & b.files
    if shared:
        return 0.55, "file:" + sorted(shared)[0]
    return 0.0, ""


def _link(a: _Features, b: _Features) -> tuple[float, str]:
    """All merge evidence. A shared file or an identical explicit topic proves
    the same goal; same cwd only counts when the titles also match, so one
    folder holding unrelated tasks is not merged."""
    strong, reason = _strong_link(a, b)
    if strong:
        return strong, reason
    if a.topic and len(a.topic) >= 6 and a.topic == b.topic:
        return 0.6, "topic:" + a.topic
    if (a.cwd and a.cwd == b.cwd and a.title_key
            and a.title_key == b.title_key):
        return 0.5, "same-cwd-title"
    return 0.0, ""


def _weak_overlap(a: _Features, b: _Features) -> set:
    return (a.keywords & b.keywords) - GENERIC_TERMS


def _union(features: list[_Features]) -> list[list[int]]:
    parent = list(range(len(features)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(features)):
        for j in range(i + 1, len(features)):
            strength, _ = _link(features[i], features[j])
            if strength < 0.5:
                continue  # keyword overlap alone never merges distinct goals
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[ri] = rj
    groups: dict[int, list[int]] = {}
    for idx in range(len(features)):
        groups.setdefault(find(idx), []).append(idx)
    return list(groups.values())


def _timeline(conv: Conversation) -> list[TimelineEvent]:
    events = []
    if conv.started_at:
        events.append(TimelineEvent(
            conv.started_at, conv.source, f"开始：{conv.title}", ref=str(conv.id)))
    if conv.insight.outputs and conv.last_active:
        events.append(TimelineEvent(
            conv.last_active, conv.source,
            f"产出：{conv.insight.outputs[-1].text[:60]}", ref=str(conv.id)))
    elif conv.last_active and conv.last_active != conv.started_at:
        events.append(TimelineEvent(
            conv.last_active, conv.source, f"更新（{conv.status}）",
            ref=str(conv.id)))
    return events


def _combined_status(convs: list[Conversation]) -> str:
    ordered = sorted(convs, key=lambda c: c.last_active or "")
    latest = ordered[-1].status
    if latest == "cancelled":
        return "cancelled"
    if latest == "stalled":
        return "stalled"
    if any(c.status == "delivered" for c in convs) and latest == "delivered":
        return "delivered"
    if any(c.status == "delivered" for c in convs):
        return "active"
    return latest if latest != "unknown" else "active"


def aggregate(conversations: list[Conversation]) -> list[GoalThread]:
    usable = [c for c in conversations if c.coverage != COVERAGE_INDEX]
    features = [_features(c) for c in usable]
    clusters = _union(features)
    threads = []
    for cluster in clusters:
        convs = [usable[i] for i in cluster]
        timeline = sorted(
            [ev for c in convs for ev in _timeline(c)], key=lambda e: e.date)
        artifacts = sorted({f for c in convs for f in _features(c).files})
        confidence = _confidence(features, cluster)
        topic = _pick_topic(convs)
        title = topic or _pick_title(convs)
        blockers = [c.insight.blocker[0].text for c in convs if c.insight.blocker]
        thread = GoalThread(
            id=stable_id("goal", title), title=title, topic=topic,
            timeline=timeline,
            conversation_ids=[c.id for c in convs], artifacts=artifacts,
            status=_combined_status(convs),
            repeated_blocker=blockers[-1] if blockers else "",
            confidence=round(confidence, 2),
            facts=_facts(convs), inferences=_inferences(convs),
            work_kind=_rollup_work_kind(convs))
        if len(convs) == 1:
            thread.merge_notes.append("单会话目标，未发现跨工具接力证据")
        else:
            reasons = _merge_reasons(features, cluster)
            thread.merge_notes.append(
                f"由 {len(convs)} 个会话合并（{SEP.join(reasons)}）")
        threads.append(thread)
    return sorted(threads, key=lambda t: t.timeline[-1].date if t.timeline else "",
                  reverse=True)


def _confidence(features, cluster) -> float:
    if len(cluster) == 1:
        return 0.5
    scores = []
    for i in range(len(cluster)):
        for j in range(i + 1, len(cluster)):
            a, b = features[cluster[i]], features[cluster[j]]
            strength, _ = _link(a, b)
            weak = _weak_overlap(a, b)
            bonus = min(0.2, 0.05 * len(weak))
            scores.append(strength + bonus)
    return max(scores) if scores else 0.5


def _merge_reasons(features, cluster) -> list[str]:
    labels = {
        "file": "共享交付文件",
        "topic": "相同课题名",
        "same-cwd-title": "同目录同标题",
    }
    found: list[str] = []
    for i in range(len(cluster)):
        for j in range(i + 1, len(cluster)):
            _, reason = _link(features[cluster[i]], features[cluster[j]])
            if not reason:
                continue
            key = reason.split(":", 1)[0]
            if key in labels and labels[key] not in found:
                found.append(labels[key])
    return found or ["证据关联"]


def _meaningful(title: str) -> bool:
    t = title.strip("… ，。,;")
    return len(t) >= 2 and not t.isdigit()


def _pick_title(convs: list[Conversation]) -> str:
    titled = [c for c in convs if c.title and _meaningful(c.title)]
    if not titled:
        return "未命名目标"
    return sorted(titled, key=lambda c: len(c.title))[0].title


def _pick_topic(convs: list[Conversation]) -> str:
    topics = [c.topic for c in convs if c.topic]
    return sorted(topics, key=len, reverse=True)[0] if topics else ""


def _facts(convs: list[Conversation]) -> list[str]:
    facts = []
    for c in convs:
        if c.insight.outputs:
            facts.append(f"[{c.source}] 已产出：{c.insight.outputs[-1].text[:80]}")
        if c.insight.blocker:
            facts.append(f"[{c.source}] 卡点：{c.insight.blocker[-1].text[:80]}")
    return facts


def _inferences(convs: list[Conversation]) -> list[str]:
    infs = []
    if len({c.source for c in convs}) > 1:
        infs.append("推断：这是同一目标在多个 Agent 间的接力（基于具体证据，非通用词）")
    return infs


def _rollup_work_kind(convs: list[Conversation]) -> str:
    """Roll member conversations up to one thread-level work nature.

    All-gig stays gig; any durable member keeps the thread durable; a mix with
    no durable falls back to gig; otherwise unknown.
    """
    kinds = [c.work_kind for c in convs]
    if kinds and all(k == WORK_GIG for k in kinds):
        return WORK_GIG
    if WORK_DURABLE in kinds:
        return WORK_DURABLE
    if WORK_GIG in kinds:
        return WORK_GIG
    return WORK_UNKNOWN
