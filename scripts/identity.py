"""Identity and mainline inference — rule-based, standard library only.

The mainline is inferred primarily from the on-disk evidence (signal titles,
details and paths), with the explicit profile used as a strong hint when
present. The resulting :class:`MainlineProfile` drives alignment weighting in
``prioritize`` so off-mainline tasks are de-prioritized rather than removed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Strongly distinguishing vocabulary. Generic words such as "项目"/"project"
# are deliberately excluded because they appear for both students and workers.
STUDENT_TERMS: list[str] = [
    "考研", "论文", "作业", "绩点", "保研", "留学", "六级", "四级", "考试",
    "复习", "真题", "导师", "毕业", "答辩", "奖学金", "录取", "选课", "开题",
    "毕业设计", "课程", "报名", "申请", "实习", "简历",
    "thesis", "paper", "exam", "assignment", "course", "internship",
    "resume", "scholarship", "dissertation", "syllabus",
]

WORKER_TERMS: list[str] = [
    "绩效", "晋升", "周报", "生产", "客户", "上线", "运维", "报销", "考勤",
    "述职", "迭代", "部署", "需求", "团队",
    "deploy", "production", "stakeholder", "okr", "kpi",
    "backlog", "release", "sprint", "standup",
]

# Identity -> life domains that count as mainline. Domain names mirror
# prioritize.DOMAIN_BY_KIND. Stagnation is always treated as a core signal.
MAINLINE_DOMAINS: dict[str, list[str]] = {
    "student": ["学业", "状态与启动", "申请与职业"],
    "worker": ["技能与项目", "目标与项目", "状态与启动", "申请与职业"],
}

# Stage labels that can be recognized directly from the evidence.
STAGE_TERMS: list[str] = [
    "大一", "大二", "大三", "大四", "研一", "研二", "研三", "博士", "硕士",
    "考研", "备考", "应届", "实习", "毕业",
]

IDENTITY_LABEL = {
    "student": "学生",
    "worker": "职场",
    "gap": "间隔期",
    "unknown": "未知",
}


@dataclass
class MainlineProfile:
    identity: str = "unknown"          # student | worker | gap | unknown
    stage: str = ""
    confidence: float = 0.0
    mainline_domains: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    explicit_goals: list[str] = field(default_factory=list)
    goal_terms: list[str] = field(default_factory=list)
    evidence_hits: dict[str, int] = field(default_factory=dict)
    source: str = "evidence"           # profile | evidence | fallback

    def to_dict(self) -> dict[str, Any]:
        return {
            "identity": self.identity,
            "identity_label": IDENTITY_LABEL.get(self.identity, "未知"),
            "stage": self.stage,
            "confidence": round(self.confidence, 2),
            "mainline_domains": self.mainline_domains,
            "keywords": self.keywords,
            "explicit_goals": self.explicit_goals,
            "goal_terms": self.goal_terms,
            "evidence_hits": self.evidence_hits,
            "source": self.source,
        }


def _signal_text(signal: Any) -> str:
    parts = [getattr(signal, "title", ""), getattr(signal, "detail", ""),
             getattr(signal, "path", "")]
    return " ".join(str(p) for p in parts if p).lower()


def _count_hits(text: str, terms: list[str]) -> tuple[int, list[str]]:
    hits = 0
    matched: list[str] = []
    for term in terms:
        n = text.count(term.lower())
        if n:
            hits += n
            matched.append(term)
    return hits, matched


def _detect_stage(profile: dict[str, Any], texts: str) -> str:
    explicit = str(profile.get("stage") or "").strip()
    if explicit:
        return explicit
    for term in STAGE_TERMS:
        if term in texts:
            return term
    return ""


def _goal_keywords(profile: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    keywords: list[str] = []
    phrases: list[str] = []
    goal_terms: list[str] = []
    for goal in profile.get("goals") or []:
        goal = str(goal).strip()
        if not goal:
            continue
        phrases.append(goal)
        keywords.append(goal)
        # Also register short content words inside the goal so that evidence
        # files referencing the same topic align even without the full phrase.
        for token in ("考研", "六级", "四级", "实习", "论文", "考试", "作品集",
                      "留学", "保研", "证书", "项目"):
            if token in goal:
                if token not in keywords:
                    keywords.append(token)
                if token not in goal_terms:
                    goal_terms.append(token)
    return keywords, phrases, goal_terms


def infer_mainline(signals: list[Any], profile: dict[str, Any] | None = None
                   ) -> MainlineProfile:
    profile = profile or {}
    texts = " ".join(_signal_text(s) for s in signals)

    student_hits, student_matched = _count_hits(texts, STUDENT_TERMS)
    worker_hits, worker_matched = _count_hits(texts, WORKER_TERMS)
    total = student_hits + worker_hits

    explicit_identity = str(profile.get("identity") or "").strip().lower()
    identity = "unknown"
    confidence = 0.0
    source = "evidence"

    if explicit_identity in ("student", "学生", "worker", "职场", "gap", "间隔期"):
        identity = ("student" if explicit_identity in ("student", "学生")
                    else "worker" if explicit_identity in ("worker", "职场")
                    else "gap")
        confidence = 0.9
        source = "profile"
    elif total:
        share = max(student_hits, worker_hits) / total
        if share >= 0.62 and max(student_hits, worker_hits) >= 2:
            identity = "student" if student_hits > worker_hits else "worker"
            confidence = min(0.9, 0.5 + 0.35 * share)
        else:
            identity = "unknown"
            confidence = 0.3

    mainline_domains = MAINLINE_DOMAINS.get(identity, [])
    keywords, goal_phrases, goal_terms = _goal_keywords(profile)
    if identity == "student":
        for term in student_matched:
            if term not in keywords:
                keywords.append(term)
    elif identity == "worker":
        for term in worker_matched:
            if term not in keywords:
                keywords.append(term)

    return MainlineProfile(
        identity=identity,
        stage=_detect_stage(profile, texts),
        confidence=round(confidence, 2),
        mainline_domains=mainline_domains,
        keywords=keywords,
        explicit_goals=goal_phrases,
        goal_terms=goal_terms,
        evidence_hits={"student": student_hits, "worker": worker_hits},
        source=source,
    )
