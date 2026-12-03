'''Classify one-off gigs vs compounding (durable) work.

gig: one effort -> one deliverable, closed (AI scoring/annotation piecework and
closed Q&A). durable: one effort -> repeated deliverables/growth (a reused tool,
Skill, codebase, template, thesis or product). Gig rules are high precision;
durable needs positive evidence; otherwise unknown. Signals are auditable.
'''
from __future__ import annotations

import re
from collections import Counter, defaultdict

from models import WORK_DURABLE, WORK_GIG, WORK_UNKNOWN, Conversation

GENERIC_FILES = frozenset({
    'config.json', 'settings.json', 'package.json', 'package-lock.json',
    'readme.md',
    'workspace.json', 'tsconfig.json', '.gitignore', 'database.db',
    'index.js', 'index.ts', 'main.py', 'app.py', 'requirements.txt',
    'makefile', 'state.vscdb', 'tasks-index.sqlite', 'workbuddy.db',
    'app.xml', 'core.xml', 'common.py', 'core.py', 'config.toml',
    'config.yaml', 'results.json', 'node.js', 'next.js', 'prompt.md',
    'index.html', 'rubrics.json', 'render.py', 'codex.py',
    'robots.txt', 'auth.json', 'sha256sums.txt', 'gitlab-ci.yml',
    'p5.js', 'u.s.c', 'v_audit.md',
})
REAL_EXTS = frozenset({
    'py', 'js', 'ts', 'jsx', 'tsx', 'json', 'jsonl', 'md', 'txt', 'docx',
    'doc', 'xlsx', 'xls', 'csv', 'pdf', 'yaml', 'yml', 'toml', 'html', 'htm',
    'css', 'db', 'sqlite', 'sql', 'zip', 'tar', 'gz', 'xml', 'png', 'jpg',
    'jpeg', 'gif', 'sh', 'java', 'c', 'cpp', 'h', 'hpp', 'ipynb', 'go', 'rs',
    'rb', 'php', 'vue', 'ppt', 'pptx', 'dxf', 'step', 'stp', 'sldprt',
})
GENERIC_STEMS = frozenset({
    'verify', 'gen', 'common', 'core', 'config', 'findings', 'baseline',
    'result', 'results', 'search', 'add', 'headers', 'openclaw', 'decision',
    'table', 'assumption', 'register', 'render', 'harness', 'grounding',
    'loads', 'power', 'sources', 'segments', 'matrix', 'index', 'prompt',
    'rubrics', 'build', 'utils', 'helper', 'tplv', 'thumbnail', 'image',
    'screenshot', 'clipboard', 'canonical', 'review',
})
SEP = '、'
HEX_RE = re.compile(r'^[0-9a-f]{12,}$')
LEAD_RE = re.compile(r'^\d+[_\-]')
FILE_RE = re.compile(r'[A-Za-z0-9_./\\\-]+\.[a-zA-Z0-9]{1,5}')

GIG_PATTERNS = [
    re.compile(r'^\d{3,}[-_]'),
    re.compile(r'标准答案|标答|码道|期返修|期-返修'),
    re.compile(r'(评分|评审|评估|质检|打分).{0,6}(模型|表现|回复|任务)'),
    re.compile(r'^(用XLOOKUP|用嵌套IF|用SORT|用VLOOKUP|用INDEX)'),
]
QUESTION_WORDS = (
    '出题', '题库', '测试题', '决策题', '决策类', '决策分析', '题目精选',
    '开放推荐', '高经济', 'taxonomy', '评分点', '评估规范', '多维度评估', '题目',
)
GIG_CWD = (
    '质检', '高经济', '汽车专项', '长程任务', '任务推进', '第一批',
    '返修', '储备', '福尔摩斯', '领航计划', '回声计划', '试标',
    'skills-excel', 'aau-', '100个跨学科',
)
EXEC_MARKERS = ('试标', 'rubrics', '评分细则', '评分表', '标注任务',
                '评估任务', '评价打分', '按考点', '横评', '评价大模型',
                '核查各模型', '评估两个模型')
EVAL_CWD = 'm-m-m-m'
EVAL_TITLE = ('评测', '评价', '评估', '众测', '横评', '测试', '考点')
SELF_OWNED = ('我的硕士论文', '我的期刊论文', '我的论文', '我的简历',
              '我要投简历', '我投简历')
PROTECT = (
    '求职', '简历', '择业', '合同', '协议', '辞退', '外包', '我家', '我的',
    '论文', '开题', '书稿', '期刊',
)
OWNED_PRODUCT = ('词光',)
BUILD_WORDS = (
    '设计', '开发', '搭建', '规划', '迭代', '封装', '构建', '自研', '梳理', '优化',
)
STRONG_ENT = ('技能', 'skill', '网页', '小程序', '代码库', '书稿', 'exe', '简历')
WEAK_ENT = ('系统', '平台', '产品', '模型', '工具')
PROJECT_MARK = ('水肥', '宿州', '作物生长', '砂姜黑土', '自研')
TOOLCHAIN = ('中转站', '网关', 'openclaw', '配置', 'config')
# Third-party tools that are operated rather than owned. Configuring/updating
# them or fixing a startup error is one-off ops, not a reusable personal asset,
# unless an explicit self-built product/project signal is also present.
THIRD_PARTY_TOOLS = ('openclaw',)
OPS_MARKERS = (
    'gateway', 'openclaw update', '配置错误', '启动失败', 'anomaly',
    'missing-meta', '终端', '能直接复制使用', '重新发一个', '日志', 'doctor',
)
ACADEMIC = ('论文', '期刊', '开题', '学报', '参考文献', '小论文', 'sci')
PROJECT_CWD = ('草稿', '记账', '日常问答')
SELF_MARK = ('我的', '我们', '本课题组', '我课题组', '本校', '本人')

NUM_RE = re.compile(r'\d+')
PUNCT_RE = re.compile(r'#[_\-\s]+')
CLUSTER_RE = re.compile(r'\d|任务|题|模型|评分|质检')


def _pattern(t):
    return PUNCT_RE.sub('-', NUM_RE.sub('#', t or '')).strip('-')


def _norm_file(raw):
    base = raw.lower().replace('\\', '/').lstrip('./').split('/')[-1]
    if base in GENERIC_FILES or len(base) < 5:
        return None
    stem, _, ext = base.rpartition('.')
    if ext not in REAL_EXTS:
        return None
    if not any(ch.isalpha() for ch in stem) or stem.startswith('_'):
        return None
    if 'clipboard' in stem or HEX_RE.match(stem) or 'reviewer' in stem:
        return None
    core = re.sub(r'\d+', '', LEAD_RE.sub('', stem)).strip('_-.')
    stems = {s for s in re.split(r'[_\-]', core) if s}
    if not stems or stems & GENERIC_STEMS:
        return None
    return base


def _text(conv):
    return ' '.join([conv.title or ''] + [m.text for m in conv.messages])


def _cwd_gig(cwd):
    low = (cwd or '').lower()
    return any(w in low for w in GIG_CWD)


def _gig(conv, registry):
    title = conv.title or ''
    low = title.lower()
    out = []
    protected = any(w in title for w in PROTECT)
    for i, pat in enumerate(GIG_PATTERNS):
        m = pat.search(title)
        if not m:
            continue
        if i == 0 and (protected or any(w in title for w in OWNED_PRODUCT)):
            continue
        out.append('计件特征：' + m.group(0))
    if not protected:
        q = [w for w in QUESTION_WORDS if w in low]
        if q:
            out.append('题库/出题语境：' + SEP.join(q[:3]))
    if _cwd_gig(conv.cwd):
        hit = next(w for w in GIG_CWD if w in (conv.cwd or '').lower())
        out.append('计件工作区目录：' + hit)
    if EVAL_CWD in (conv.cwd or '').lower():
        th = [w for w in EVAL_TITLE if w in title]
        if th:
            out.append('评测工作区+评测任务：' + SEP.join(th[:2]))
    self_owned = any(p in title for p in SELF_OWNED)
    e = [w for w in EXEC_MARKERS if w in _text(conv).lower()]
    if e and not self_owned:
        out.append('评测执行语境：' + SEP.join(e[:3]))
    body_low = _text(conv).lower()
    if any(t in body_low for t in THIRD_PARTY_TOOLS):
        ops = [w for w in OPS_MARKERS if w in body_low]
        self_build = (any(w in title for w in OWNED_PRODUCT)
                      or any(w in title for w in PROJECT_MARK)
                      or any(w in low for w in STRONG_ENT))
        if ops and not self_build:
            out.append('第三方工具运维：一次性配置/排障（' + SEP.join(ops[:3]) + '）')
    p = _pattern(title)
    if registry[p] >= 4 and CLUSTER_RE.search(title):
        out.append(f'属于 {registry[p]} 个同构编号/模板任务之一')
    return out


def _durable(conv, reuse, id_map):
    title = conv.title or ''
    low = title.lower()
    text = _text(conv)
    has_out = bool(conv.insight.outputs)
    out = []
    for key in sorted({k for k in (_norm_file(x) for x in FILE_RE.findall(text)) if k}):
        ids = reuse.get(key, set())
        if len(ids) < 2:
            continue
        members = [id_map[i] for i in ids]
        in_gig = sum(1 for c in members if _cwd_gig(c.cwd))
        if (in_gig / len(members)) < 0.5:
            out.append(f'复用资产：{key} 被 {len(members)} 个会话共同推进')
    owned = [w for w in OWNED_PRODUCT if w in title]
    if owned:
        out.append('自有产品迭代：' + SEP.join(owned))
    build = [w for w in BUILD_WORDS if w in title]
    strong = [w for w in STRONG_ENT if w in low]
    weak = [w for w in WEAK_ENT if w in low]
    acad = [w for w in ACADEMIC if w in low or w in (conv.cwd or '').lower()]
    project = any(w in title for w in PROJECT_MARK)
    safe_cwd = any(w in (conv.cwd or '').lower() for w in PROJECT_CWD)
    self_hit = [w for w in SELF_MARK if w in text]
    if strong and (safe_cwd or self_hit or (build and has_out)):
        out.append('个人可复用资产：' + SEP.join(strong[:2]))
    if acad and (safe_cwd or self_hit):
        out.append('学术成果推进：' + SEP.join(acad[:2]))
    weak_ent = weak if project else []
    if build and weak_ent and has_out:
        out.append(f'个人项目建设：{SEP.join(weak_ent[:2])}（{SEP.join(build[:2])}）')
    if project and self_hit and has_out and not strong:
        marks = [w for w in PROJECT_MARK if w in title]
        out.append('自研项目推进：' + SEP.join(marks[:2]))
    tc = [w for w in TOOLCHAIN if w in low]
    self_build = bool(owned or project or strong or (acad and self_hit))
    if tc and has_out and self_build:
        out.append('个人工具链配置：' + SEP.join(tc[:2]))
    return out


def _one(conv, registry, reuse, id_map):
    if conv.meta_identity:
        conv.work_kind = WORK_GIG
        conv.gig_signals = ['闭环问答：模型身份/版本问题，无待推进事项']
        return
    if conv.query_only:
        conv.work_kind = WORK_GIG
        conv.gig_signals = ['闭环问答：单轮临时查询，无产出与复用']
        return
    gig, dur = _gig(conv, registry), _durable(conv, reuse, id_map)
    conv.gig_signals, conv.durable_signals = gig, dur
    if any(s.startswith('自有产品迭代') for s in dur):
        conv.work_kind = WORK_DURABLE
    elif gig:
        conv.work_kind = WORK_GIG
    elif dur:
        conv.work_kind = WORK_DURABLE
    else:
        conv.work_kind = WORK_UNKNOWN


def classify_all(conversations):
    registry = Counter(_pattern(c.title) for c in conversations)
    reuse = defaultdict(set)
    for c in conversations:
        for k in {x for x in (_norm_file(v) for v in FILE_RE.findall(_text(c))) if x}:
            reuse[k].add(c.id)
    id_map = {c.id: c for c in conversations}
    for c in conversations:
        _one(c, registry, reuse, id_map)
    return conversations
