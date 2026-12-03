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
from models import (COVERAGE_INDEX, Conversation, GoalThread, TimelineEvent)

FILE_RE = re.compile(r"[A-Za-z0-9_./\\\-]+\.[a-zA-Z0-9]{1,5}")
WORD_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{2,}|[一-鿿]{2,6}")
GENERIC_TERMS = {
    "论文", "项目", "简历", "代码", "问题", "任务", "东西", "事情", "帮我",
    "一下", "需要", "这个", "那个", "我们", "你们", "可以", "怎么", "什么",
    "code", "project", "thesis", "resume", "file", "help", "need", "want",
    "please", "thing", "issue", "task", "with", "that", "this", "have",
}
MERGE_THRESHOLD = 0.4


@dataclass
class _Features:
    conv_id: str
    paths: set = field(default_factory=set)
    files: set = field(default_factory=set)
    project: str = ""
    keywords: set = field(default_factory=set)


def _project_name(conv: Conversation) -> str:
    if conv.cwd:
        return re.split(r"[\\/]", conv.cwd.rstrip("/\\"))[-1].lower()
    return ""


def _features(conv: Conversation) -> _Features:
    text = " ".join([conv.title or ""]
                    + [e.text for e in conv.insight.initial_intent])
    paths = {conv.cwd} if conv.cwd else set()
    files = set(FILE_RE.findall(text))
    keywords = {w.lower() for w in WORD_RE.findall(text)
                if w.lower() not in GENERIC_TERMS}
    return _Features(conv.id, paths, files, _project_name(conv), keywords)


def _similarity(a: _Features, b: _Features) -> tuple[float, list]:
    score = 0.0
    if a.files & b.files:
        score += 0.5
    if a.paths & b.paths:
        score += 0.35
    if a.project and a.project == b.project:
        score += 0.3
    concrete = sorted((a.keywords & b.keywords) - GENERIC_TERMS)
    if concrete:
        score += min(0.3, 0.1 * len(concrete))
    return score, concrete


def _union(features: list[_Features]) -> list[list[int]]:
    parent = list(range(len(features)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(features)):
        for j in range(i + 1, len(features)):
            score, concrete = _similarity(features[i], features[j])
            if score >= MERGE_THRESHOLD:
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
        title = _pick_title(convs)
        blockers = [c.insight.blocker[0].text for c in convs if c.insight.blocker]
        thread = GoalThread(
            id=stable_id("goal", title), title=title, timeline=timeline,
            conversation_ids=[c.id for c in convs], artifacts=artifacts,
            status=_combined_status(convs),
            repeated_blocker=blockers[-1] if blockers else "",
            confidence=round(confidence, 2),
            facts=_facts(convs), inferences=_inferences(convs))
        if len(convs) == 1:
            thread.merge_notes.append("单会话目标，未发现跨工具接力证据")
        else:
            thread.merge_notes.append(
                f"由 {len(convs)} 个会话基于共享文件/路径/具体词合并")
        threads.append(thread)
    return sorted(threads, key=lambda t: t.timeline[-1].date if t.timeline else "",
                  reverse=True)


def _confidence(features, cluster) -> float:
    if len(cluster) == 1:
        return 0.5
    scores = []
    for i in range(len(cluster)):
        for j in range(i + 1, len(cluster)):
            score, _ = _similarity(features[cluster[i]], features[cluster[j]])
            scores.append(score)
    return max(scores) if scores else 0.5


def _pick_title(convs: list[Conversation]) -> str:
    titled = [c for c in convs if c.title]
    if not titled:
        return convs[0].id
    return sorted(titled, key=lambda c: len(c.title))[-1].title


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
