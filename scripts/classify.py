"""Work-nature classification: separate one-off gigs from compounding work.

This stage runs after every source has been read and understood, so it can use
global context that per-conversation understanding cannot see:

* a registry of structurally identical (templated, numbered) conversations;
* a reuse graph built from concrete files/assets mentioned across conversations;
* explicit asset-building and personal-entity language.

Two effort patterns are distinguished:

* ``gig``      one effort -> one deliverable, closed and not returned to. This
               includes AI scoring/annotation piecework and closed one-off Q&A.
* ``durable``  one effort -> repeated deliverables or compounding growth: a
               tool, Skill, codebase, template, thesis or product that is reused
               and iterated across separate conversations and days.

Classification is conservative. Gig uses high-precision hard rules (verified on
real data with zero personal-business false positives); durable needs positive
evidence; anything short of either stays ``unknown`` rather than being forced.
Every decision records human-readable, auditable signals.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from models import (WORK_DURABLE, WORK_GIG, WORK_UNKNOWN, Conversation)

# A concrete file mention. Generic/config files cannot identify one deliverable.
FILE_RE = re.compile(r"[A-Za-z0-9_./\\\-]+\.[a-zA-Z0-9]{1,5}")
GENERIC_FILES = frozenset({
    "config.json", "package.json", "package-lock.json", "readme.md",
    "workspace.json", "tsconfig.json", ".gitignore", "database.db",
    "index.js", "index.ts", "main.py", "app.py", "requirements.txt",
    "makefile", "state.vscdb", "tasks-index.sqlite", "workbuddy.db",
    "app.xml", "core.xml",
})
# Only real file extensions count; measurements like 0.4mm / 44.19 never do.
REAL_EXTENSIONS = frozenset({
    "py", "js", "ts", "jsx", "tsx", "json", "jsonl", "md", "txt", "docx",
    "doc", "xlsx", "xls", "csv", "pdf", "yaml", "yml", "toml", "html", "htm",
    "css", "db", "sqlite", "sql", "zip", "tar", "gz", "xml", "png", "jpg",
    "jpeg", "gif", "sh", "java", "c", "cpp", "h", "hpp", "ipynb", "go", "rs",
    "rb", "php", "vue", "ppt", "pptx", "dxf", "step", "stp", "sldprt",
})

# High-precision piecework patterns (numbered task ids, standard answers,
# model-scoring actions, templated spreadsheet drills, question-set titles).
GIG_PATTERNS = [
    re.compile(r"^\d{3,}[-_]"),
    re.compile(r"标准答案|标答|码道|期返修|期-返修"),
    re.compile(r"(评分|评审|评估|质检|打分).{0,6}(模型|表现|回复|任务)"),
    re.compile(r"^(用XLOOKUP|用嵌套IF|用SORT|用VLOOKUP|用INDEX)"),
    re.compile(r"高经济|开放推荐|题目精选|难题精选"),
]

# Building a reusable asset (must be backed by output/reuse, not a bare word).
DURABLE_ASSET_WORDS = (
    "skill", "工具", "工作流", "模板", "框架", "封装", "可复用", "集优",
    "沉淀", "方法论", "组件", "组件库", "资产", "代码库", "函数库",
)
# The person's own long-running academic/business entities.
PERSONAL_ENTITY_WORDS = (
    "论文", "书稿", "简历", "求职", "产品", "平台", "系统", "专利",
)

# A numbered/templated title reduced to a structural pattern.
_NUMBER_RE = re.compile(r"\d+")
_PUNCT_RE = re.compile(r"[#\-_\s]+")
# A member of a large templated cluster that also carries task/question markers.
_CLUSTER_MARKER = re.compile(r"\d|任务|题|模型|评分|质检")


def _pattern(title: str) -> str:
    t = _NUMBER_RE.sub("#", title or "")
    return _PUNCT_RE.sub("-", t).strip("-")


def _norm_file(raw: str) -> str | None:
    """Normalise a mention to a distinctive real-file basename, else None."""
    fl = raw.lower().replace("\\", "/").lstrip("./")
    base = fl.split("/")[-1]
    if base in GENERIC_FILES or len(base) < 5:
        return None
    stem, _, ext = base.rpartition(".")
    if ext not in REAL_EXTENSIONS:
        return None
    if not any(ch.isalpha() for ch in stem):  # pure-number stem: a measurement
        return None
    return base


def _all_text(conv: Conversation) -> str:
    return " ".join([conv.title or ""]
                    + [m.text for m in conv.messages])


def _build_registry(conversations: list[Conversation]) -> Counter:
    return Counter(_pattern(c.title) for c in conversations)


def _build_reuse(conversations: list[Conversation]) -> dict[str, set]:
    """Distinctive file -> set of conversations that mention it."""
    reuse: dict[str, set] = defaultdict(set)
    for conv in conversations:
        keys = {k for k in (_norm_file(x) for x in FILE_RE.findall(_all_text(conv)))
                if k}
        for key in keys:
            reuse[key].add(conv.id)
    return reuse


def _gig_hard(conv: Conversation, registry: Counter) -> list[str]:
    title = conv.title or ""
    signals: list[str] = []
    for pat in GIG_PATTERNS:
        match = pat.search(title)
        if match:
            signals.append(f"计件特征：{match.group(0)}")
    pattern = _pattern(title)
    if registry[pattern] >= 4 and _CLUSTER_MARKER.search(title):
        signals.append(f"属于 {registry[pattern]} 个同构编号/模板任务之一")
    return signals


def _durable_evidence(conv: Conversation, reuse: dict[str, set]) -> list[str]:
    text = _all_text(conv)
    signals: list[str] = []
    # Reused concrete asset: a distinctive file this conversation touches is
    # also worked on by at least one other conversation (a real handoff/reuse).
    shared = sorted({k for k in (_norm_file(x) for x in FILE_RE.findall(text))
                     if k and len(reuse.get(k, ())) >= 2})
    for key in shared[:3]:
        signals.append(f"复用资产：{key} 被 {len(reuse[key])} 个会话共同推进")
    has_output = bool(conv.insight.outputs)
    asset_hits = [w for w in DURABLE_ASSET_WORDS if w in text.lower()]
    if asset_hits and has_output:
        signals.append("构建可复用资产：" + "、".join(asset_hits[:3]))
    personal_hits = [w for w in PERSONAL_ENTITY_WORDS if w in text]
    if personal_hits and has_output:
        signals.append("个人学业/业务实体：" + "、".join(personal_hits[:2]))
    return signals


def _classify_one(conv: Conversation, registry: Counter,
                  reuse: dict[str, set]) -> None:
    # Closed one-off questions (identity/query-only) are non-compounding by
    # definition; record why so they can be reported separately from piecework.
    if conv.meta_identity:
        conv.work_kind = WORK_GIG
        conv.gig_signals = ["闭环问答：模型身份/版本问题，无待推进事项"]
        return
    if conv.query_only:
        conv.work_kind = WORK_GIG
        conv.gig_signals = ["闭环问答：单轮临时查询，无产出与复用"]
        return

    gig_signals = _gig_hard(conv, registry)
    durable_signals = _durable_evidence(conv, reuse)

    # High-precision gig rules win unless there is concrete reuse evidence,
    # which is the one signal strong enough to keep a target in the main list.
    reuse_signals = [s for s in durable_signals if s.startswith("复用资产")]
    if gig_signals and not reuse_signals:
        conv.work_kind = WORK_GIG
        conv.gig_signals = gig_signals
        conv.durable_signals = durable_signals
        return
    if durable_signals:
        conv.work_kind = WORK_DURABLE
        conv.gig_signals = gig_signals
        conv.durable_signals = durable_signals
        return
    conv.work_kind = WORK_UNKNOWN
    conv.gig_signals = gig_signals
    conv.durable_signals = durable_signals


def classify_all(conversations: list[Conversation]) -> list[Conversation]:
    registry = _build_registry(conversations)
    reuse = _build_reuse(conversations)
    for conv in conversations:
        _classify_one(conv, registry, reuse)
    return conversations
