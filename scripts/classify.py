"""Work-nature classification: separate one-off gigs from compounding work.

This stage runs after every source has been read and understood, so it can use
global context that per-conversation understanding cannot see:

* a registry of structurally identical (templated, numbered) conversations;
* a reuse graph built from concrete files/assets mentioned across conversations;
* working-directory names and in-text evaluation-execution markers;
* explicit owned-product and asset-building language.

Two effort patterns are distinguished:

* ``gig``      one effort -> one deliverable, closed and not returned to. This
               includes AI scoring/annotation piecework and closed one-off Q&A.
* ``durable``  one effort -> repeated deliverables or compounding growth: a
               tool, Skill, codebase, template, thesis or product that is reused
               and iterated across separate conversations and days.

Classification is conservative. Gig uses high-precision rules (verified on real
data with zero personal-business false positives); durable needs positive
evidence; bare words such as "tool/framework/product" never decide on their own
because question-bank text is full of them. Anything short of either stays
``unknown`` rather than being forced. Every decision records auditable signals.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from models import (WORK_DURABLE, WORK_GIG, WORK_UNKNOWN, Conversation)

# --- File mention detection -------------------------------------------------
FILE_RE = re.compile(r"[A-Za-z0-9_./\\\-]+\.[a-zA-Z0-9]{1,5}")
GENERIC_FILES = frozenset({
    "config.json", "package.json", "package-lock.json", "readme.md",
    "workspace.json", "tsconfig.json", ".gitignore", "database.db",
    "index.js", "index.ts", "main.py", "app.py", "requirements.txt",
    "makefile", "state.vscdb", "tasks-index.sqlite", "workbuddy.db",
    "app.xml", "core.xml", "common.py", "core.py", "config.toml",
    "config.yaml", "results.json", "node.js", "next.js", "prompt.md",
    "index.html", "rubrics.json", "render.py", "codex.py",
})
# Only real file extensions count; measurements like 0.4mm / 44.19 never do.
REAL_EXTENSIONS = frozenset({
    "py", "js", "ts", "jsx", "tsx", "json", "jsonl", "md", "txt", "docx",
    "doc", "xlsx", "xls", "csv", "pdf", "yaml", "yml", "toml", "html", "htm",
    "css", "db", "sqlite", "sql", "zip", "tar", "gz", "xml", "png", "jpg",
    "jpeg", "gif", "sh", "java", "c", "cpp", "h", "hpp", "ipynb", "go", "rs",
    "rb", "php", "vue", "ppt", "pptx", "dxf", "step", "stp", "sldprt",
})
_HEX_NAME_RE = re.compile(r"^[0-9a-f]{12,}$")
# Core stems that mark generic pipeline/utility files, not owned assets.
GENERIC_STEMS = frozenset({
    "verify", "gen", "common", "core", "config", "findings", "baseline",
    "result", "results", "search", "add", "headers", "openclaw", "decision",
    "table", "assumption", "register", "render", "harness", "grounding",
    "loads", "power", "sources", "segments", "matrix", "index", "prompt",
    "rubrics", "build", "utils", "helper", "tplv", "thumbnail", "image",
    "screenshot", "clipboard", "canonical", "review",
})
_LEAD_NUM_RE = re.compile(r"^\d+[_\-]")

# --- Gig signals ------------------------------------------------------------
# Numbered task id, standard answer, model-scoring action, spreadsheet drill.
GIG_PATTERNS = [
    re.compile(r"^\d{3,}[-_]"),
    re.compile(r"标准答案|标答|码道|期返修|期-返修"),
    re.compile(r"(评分|评审|评估|质检|打分).{0,6}(模型|表现|回复|任务)"),
    re.compile(r"^(用XLOOKUP|用嵌套IF|用SORT|用VLOOKUP|用INDEX)"),
]
# Question-bank / item-authoring wording in the title.
QUESTION_WORDS = (
    "出题", "题库", "测试题", "决策题", "决策类", "决策分析", "题目精选",
    "开放推荐", "高经济", "taxonomy", "评分点", "评估规范", "多维度评估",
    "题目",
)
# Working-directory fragments that name a piecework workspace.
GIG_CWD_WORDS = (
    "质检", "高经济", "汽车专项", "长程任务", "任务推进", "第一批",
    "返修", "储备", "福尔摩斯", "领航计划", "回声计划", "试标",
    "skills-excel", "aau-", "100个跨学科",
)
# In-text markers that an evaluation/annotation run is being executed.
EXEC_MARKERS = ("试标", "rubrics", "评分细则", "评分表", "标注任务")
# Personal-business wording that suppresses the numbered-id and question rules.
PERSONAL_PROTECT_WORDS = (
    "求职", "简历", "择业", "合同", "协议", "辞退", "外包", "我家", "我的",
    "论文", "开题", "书稿", "期刊",
)

# --- Durable signals --------------------------------------------------------
# Owned products that keep durable status even under a numbered folder.
OWNED_PRODUCT_WORDS = ("词光",)
# A build action on an owned entity in the title, backed by real output.
BUILD_ACTION_WORDS = (
    "设计", "开发", "搭建", "规划", "迭代", "封装", "构建", "自研", "梳理",
    "优化",
)
OWNED_ENTITY_WORDS = (
    "技能", "skill", "网页", "系统", "平台", "产品", "小程序", "工具",
    "代码库", "书稿", "模型", "exe", "简历",
)
# Personal AI toolchain/gateway configuration.
TOOLCHAIN_WORDS = ("中转站", "网关", "openclaw", "配置", "config")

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
    if stem.startswith("_"):                  # batch attachment / temp file
        return None
    if "clipboard" in stem or _HEX_NAME_RE.match(stem):
        return None
    # Reduce to core stems (drop a leading number and version suffix) and reject
    # generic pipeline/utility names such as verify.py / gen_extra.py / 00_table.
    core = _LEAD_NUM_RE.sub("", stem)
    core = re.sub(r"\d+", "", core)          # gen3 -> gen, v3 -> v
    core = core.strip("_-.")
    stems = {s for s in re.split(r"[_\-]", core) if s}
    if not stems:                             # pure version/number, e.g. v3
        return None
    if stems & GENERIC_STEMS:
        return None
    return base


def _all_text(conv: Conversation) -> str:
    return " ".join([conv.title or ""] + [m.text for m in conv.messages])


def _cwd_is_gig(cwd: str | None) -> bool:
    low = (cwd or "").lower()
    return any(w in low for w in GIG_CWD_WORDS)


def _build_registry(conversations: list[Conversation]) -> Counter:
    return Counter(_pattern(c.title) for c in conversations)


def _build_reuse(conversations: list[Conversation]) -> dict[str, set]:
    """Distinctive real file -> set of conversations that mention it."""
    reuse: dict[str, set] = defaultdict(set)
    for conv in conversations:
        keys = {k for k in (_norm_file(x) for x in FILE_RE.findall(_all_text(conv)))
                if k}
        for key in keys:
            reuse[key].add(conv.id)
    return reuse


def _reuse_is_durable(conv_ids: set, id_map: dict) -> tuple[bool, int, int]:
    """A shared file is durable unless it mainly lives in piecework folders."""
    members = [id_map[i] for i in conv_ids]
    n = len(members)
    in_gig = sum(1 for c in members if _cwd_is_gig(c.cwd))
    return (in_gig / n) < 0.5, in_gig, n


def _gig_signals(conv: Conversation, registry: Counter) -> list[str]:
    title = conv.title or ""
    low = title.lower()
    signals: list[str] = []
    for idx, pat in enumerate(GIG_PATTERNS):
        match = pat.search(title)
        if not match:
            continue
        # Numbered-id rule yields to owned products and personal academic
        # entities (e.g. 61004-词光, 1126-硕士论文开题).
        if idx == 0 and (
                any(w in title for w in OWNED_PRODUCT_WORDS)
                or any(w in title for w in PERSONAL_PROTECT_WORDS)):
            continue
        signals.append(f"计件特征：{match.group(0)}")
    # Question-bank wording, unless personal-business wording protects it.
    if not any(w in title for w in PERSONAL_PROTECT_WORDS):
        qhits = [w for w in QUESTION_WORDS if w in low]
        if qhits:
            signals.append("题库/出题语境：" + "、".join(qhits[:3]))
    # Piecework working directory.
    if _cwd_is_gig(conv.cwd):
        hit = next(w for w in GIG_CWD_WORDS if w in (conv.cwd or "").lower())
        signals.append(f"计件工作区目录：{hit}")
    # Evaluation-execution markers anywhere in the text.
    text = _all_text(conv)
    ehits = [w for w in EXEC_MARKERS if w in text.lower()]
    if ehits:
        signals.append("评测执行语境：" + "、".join(ehits[:3]))
    # Templated cluster.
    pattern = _pattern(title)
    if registry[pattern] >= 4 and _CLUSTER_MARKER.search(title):
        signals.append(f"属于 {registry[pattern]} 个同构编号/模板任务之一")
    return signals


def _durable_signals(conv: Conversation, reuse: dict[str, set],
                     id_map: dict) -> list[str]:
    title = conv.title or ""
    low = title.lower()
    text = _all_text(conv)
    has_output = bool(conv.insight.outputs)
    signals: list[str] = []
    # 1. A real reused asset, excluding piecework-pipeline files.
    for key in sorted({k for k in (_norm_file(x) for x in FILE_RE.findall(text))
                       if k}):
        ids = reuse.get(key, set())
        if len(ids) < 2:
            continue
        keep, _in_gig, n = _reuse_is_durable(ids, id_map)
        if keep:
            signals.append(f"复用资产：{key} 被 {n} 个会话共同推进")
    # 2. Owned product under a numbered folder (e.g. 词光小程序).
    owned = [w for w in OWNED_PRODUCT_WORDS if w in title]
    if owned:
        signals.append("自有产品迭代：" + "、".join(owned))
    # 3. Build action on an owned entity in the title, with real output.
    build = [w for w in BUILD_ACTION_WORDS if w in title]
    entity = [w for w in OWNED_ENTITY_WORDS if w in low]
    if build and entity and has_output:
        signals.append(
            f"个人项目建设：{'、'.join(entity[:2])}（{'、'.join(build[:2])}）")
    # 4. Personal toolchain/gateway configuration, with real output.
    toolchain = [w for w in TOOLCHAIN_WORDS if w in low]
    if toolchain and has_output:
        signals.append("个人工具链配置：" + "、".join(toolchain[:2]))
    return signals


def _classify_one(conv: Conversation, registry: Counter,
                  reuse: dict[str, set], id_map: dict) -> None:
    # Closed one-off questions are non-compounding by definition.
    if conv.meta_identity:
        conv.work_kind = WORK_GIG
        conv.gig_signals = ["闭环问答：模型身份/版本问题，无待推进事项"]
        return
    if conv.query_only:
        conv.work_kind = WORK_GIG
        conv.gig_signals = ["闭环问答：单轮临时查询，无产出与复用"]
        return

    gig = _gig_signals(conv, registry)
    durable = _durable_signals(conv, reuse, id_map)

    # An owned product is the strongest positive claim and stays durable even
    # when its folder looks numbered.
    if any(s.startswith("自有产品迭代") for s in durable):
        conv.work_kind = WORK_DURABLE
        conv.gig_signals, conv.durable_signals = gig, durable
    elif gig:
        # Piecework context wins: files shared inside a piecework pipeline are
        # not reusable assets, so reuse never overrides a real gig signal.
        conv.work_kind = WORK_GIG
        conv.gig_signals, conv.durable_signals = gig, durable
    elif durable:
        conv.work_kind = WORK_DURABLE
        conv.gig_signals, conv.durable_signals = gig, durable
    else:
        conv.work_kind = WORK_UNKNOWN
        conv.gig_signals, conv.durable_signals = gig, durable


def classify_all(conversations: list[Conversation]) -> list[Conversation]:
    registry = _build_registry(conversations)
    reuse = _build_reuse(conversations)
    id_map = {c.id: c for c in conversations}
    for conv in conversations:
        _classify_one(conv, registry, reuse, id_map)
    return conversations
