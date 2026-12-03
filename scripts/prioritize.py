"""Prioritization engine for the anti-stagnation Agent Pulse.

Adapters collect evidence of inactivity and unfinished business; this module
scores it transparently, classifies each item into a life domain and assigns
priority tiers. The host agent uses the ranked evidence when writing the 20
concrete life/study recommendations — it never invents facts beyond this file.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from adapters.base import (Session, Signal, SourceSnapshot, iso_to_dt, now_iso)
from identity import MainlineProfile, infer_mainline

# Mainline alignment multipliers. The final priority is the urgency score
# multiplied by one of these, so off-mainline work is de-prioritized.
ALIGN_EXPLICIT_GOAL = 1.1   # mainline domain and matches an explicit goal
ALIGN_STRONG = 1.0          # mainline domain and a mainline keyword
ALIGN_PARTIAL = 0.8         # mainline domain only, or keyword across domains
ALIGN_OFF = 0.5             # off-mainline, recently touched
ALIGN_DISTRACTION = 0.3     # off-mainline and long idle

# Recommendation quota for the 20 items (mainline / foundation / secondary).
QUOTA = {"mainline": 12, "foundation": 3, "secondary": 5}

# Base scores: how urgently each kind of evidence typically needs action.
BASE_SCORE: dict[str, float] = {
    "stagnation": 78,
    "life_admin_deadline": 70,
    "abandoned_goal": 62,
    "academic_followup": 58,
    "life_admin": 50,
    "idle_project": 45,
    "personal_note": 30,
}

# Signal kind -> life domain used for grouping.
DOMAIN_BY_KIND: dict[str, str] = {
    "stagnation": "状态与启动",
    "life_admin_deadline": "申请与职业",
    "abandoned_goal": "目标与项目",
    "academic_followup": "学业",
    "life_admin": "生活管理",
    "idle_project": "技能与项目",
    "personal_note": "个人成长",
}

TIER_RANGES = {
    "P0": (80, 100),
    "P1": (65, 79.999),
    "P2": (50, 64.999),
    "P3": (0, 49.999),
}

# A goal untouched for this many hours should be re-decided or archived.
ABANDON_HOURS = 24 * 14


def _hours_since(iso_value: str | None, now: datetime) -> float | None:
    dt = iso_to_dt(iso_value)
    if dt is None:
        return None
    return (now - dt).total_seconds() / 3600.0


def _recency_adjustment(hours: float | None) -> float:
    # Recently paused goals are cheap to resume; old ones lose momentum.
    if hours is None:
        return 0.0
    if hours <= 24:
        return 10.0
    if hours <= 72:
        return 6.0
    if hours <= 168:
        return 0.0
    if hours <= 336:
        return -8.0
    return -15.0


def _factor_adjustment(signal: Signal) -> float:
    bonus = 0.0
    factors = signal.factors or {}

    if signal.kind == "stagnation":
        idle_days = factors.get("idle_days")
        if isinstance(idle_days, (int, float)):
            bonus += min(idle_days, 14) * 0.8

    deadline = factors.get("deadline")
    if isinstance(deadline, dict):
        days_left = deadline.get("days_left")
        if deadline.get("overdue"):
            bonus += 10.0
        elif isinstance(days_left, (int, float)):
            if days_left <= 7:
                bonus += 8.0
            elif days_left <= 30:
                bonus += 4.0

    if signal.kind == "abandoned_goal":
        pending = factors.get("pending", 0)
        total = factors.get("total", 0)
        if isinstance(pending, (int, float)) and total and pending / total >= 0.8:
            bonus += 4.0
        turns = factors.get("user_turns", 0)
        if isinstance(turns, (int, float)) and turns <= 3:
            bonus += 4.0  # barely started: restart cost is low
    return bonus


def _is_urgent_deadline(signal: Signal) -> bool:
    deadline = (signal.factors or {}).get("deadline")
    if not isinstance(deadline, dict):
        return False
    if deadline.get("overdue"):
        return True
    days_left = deadline.get("days_left")
    return isinstance(days_left, (int, float)) and days_left <= 7


def _alignment(signal: Signal, domain: str, hours: float | None,
               mainline: MainlineProfile, enabled: bool = True
               ) -> tuple[float, str, bool]:
    """Return the alignment multiplier, its reason and the mainline flag."""
    if not enabled:
        return ALIGN_STRONG, "已在配置中关闭对齐降权", True
    if signal.kind == "stagnation":
        return ALIGN_STRONG, "核心停滞信号，不参与降权", True
    if mainline.identity == "unknown":
        return ALIGN_STRONG, "身份未锁定，权重不调整", True

    text = " ".join(str(p) for p in (signal.title, signal.detail, signal.path)
                    if p).lower()
    in_mainline_domain = domain in mainline.mainline_domains
    hit_goal = any(g.lower() in text for g in mainline.explicit_goals)
    hit_goal_term = any(t.lower() in text for t in mainline.goal_terms)
    hit_keyword = any(k.lower() in text for k in mainline.keywords)
    urgent = _is_urgent_deadline(signal)

    if hit_goal or hit_goal_term:
        # Explicit goals and their content words are user-declared mainline,
        # even when the evidence sits in a different domain.
        if in_mainline_domain:
            align, reason = ALIGN_EXPLICIT_GOAL, "命中显式目标且在主线领域，主线核心"
        else:
            align, reason = ALIGN_STRONG, "命中显式目标内容词，按主线对待"
        is_mainline = True
    elif in_mainline_domain and hit_keyword:
        align, reason = ALIGN_STRONG, "主线领域且命中主线关键词"
        is_mainline = True
    elif in_mainline_domain or hit_keyword:
        align, reason = ALIGN_PARTIAL, "弱相关：同领域或关键词部分命中"
        is_mainline = True
    else:
        long_idle = hours is not None and hours > 336
        if long_idle:
            align, reason = ALIGN_DISTRACTION, "非主线且长期闲置，建议重新评估或归档"
        else:
            align, reason = ALIGN_OFF, "非主线任务，降权处理"
        is_mainline = False

    if urgent and align < ALIGN_PARTIAL:
        align = ALIGN_PARTIAL
        reason += "；紧急地板保护（截止/逾期）"
        is_mainline = True
    return align, reason, is_mainline


def _tier(score: float) -> str:
    for tier, (low, high) in TIER_RANGES.items():
        if low <= score <= high:
            return tier
    return "P3"


def score_signals(signals: list[Signal], mainline: MainlineProfile,
                  now: datetime | None = None, enabled: bool = True
                  ) -> list[Signal]:
    now = now or datetime.now(timezone.utc)
    scored: list[Signal] = []
    for signal in signals:
        hours = _hours_since(signal.last_active, now)
        factors = dict(signal.factors or {})
        factors["hours_since_active"] = round(hours, 1) if hours is not None else None
        domain = DOMAIN_BY_KIND.get(signal.kind, "生活管理")
        factors["domain"] = domain
        # Stagnation and deadline urgency are driven by their own factors;
        # generic recency penalties do not apply to them.
        recency = (
            0.0
            if signal.kind in ("stagnation", "life_admin_deadline")
            else _recency_adjustment(hours)
        )
        urgency = (
            BASE_SCORE.get(signal.kind, 30.0)
            + recency
            + _factor_adjustment(signal)
        )
        urgency = max(0.0, min(100.0, urgency))

        alignment, reason, is_mainline = _alignment(
            signal, domain, hours, mainline, enabled
        )
        final = max(0.0, min(100.0, urgency * alignment))

        factors["urgency_score"] = round(urgency, 1)
        factors["alignment"] = alignment
        factors["alignment_reason"] = reason
        factors["is_mainline"] = is_mainline
        factors["priority_tier"] = _tier(final)
        scored.append(replace(signal, raw_score=round(final, 1), factors=factors))
    return sorted(scored, key=lambda s: s.raw_score, reverse=True)


def annotate_sessions(sessions: list[Session],
                      now: datetime | None = None) -> list[Session]:
    now = now or datetime.now(timezone.utc)
    annotated: list[Session] = []
    for session in sessions:
        status = session.status
        hours = _hours_since(session.last_active, now)
        if (
            status in ("interrupted", "active")
            and hours is not None
            and hours >= ABANDON_HOURS
        ):
            status = "abandoned"
        notes = list(session.notes)
        if hours is not None:
            notes.append(f"搁置了 {round(hours, 1)} 小时")
        annotated.append(replace(session, status=status, notes=notes))
    return annotated


def group_by_domain(signals: list[Signal]) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for signal in signals:
        domain = signal.factors.get("domain", "生活管理")
        entry = groups.setdefault(domain, {
            "domain": domain,
            "signals": [],
            "top_score": 0.0,
        })
        entry["signals"].append(signal)
        entry["top_score"] = max(entry["top_score"], signal.raw_score)
    grouped = [
        {
            "domain": entry["domain"],
            "top_score": round(entry["top_score"], 1),
            "signal_count": len(entry["signals"]),
            "signals": entry["signals"],
        }
        for entry in groups.values()
    ]
    return sorted(grouped, key=lambda e: e["top_score"], reverse=True)


def run_priority(snapshots: list[SourceSnapshot],
                 user_profile: dict | None = None,
                 weighting: dict | None = None) -> dict[str, Any]:
    weighting = weighting or {}
    enabled = bool(weighting.get("enabled", True))
    quota = weighting.get("quota") or QUOTA
    now = datetime.now(timezone.utc)
    all_signals: list[Signal] = []
    all_sessions: list[Session] = []
    for snapshot in snapshots:
        all_signals.extend(snapshot.signals)
        all_sessions.extend(snapshot.sessions)

    mainline = infer_mainline(all_signals, user_profile)
    scored = score_signals(all_signals, mainline, now, enabled)

    score_by_id = {s.id: s for s in scored}
    rescored_snapshots = [
        replace(
            snapshot,
            signals=[score_by_id.get(s.id, s) for s in snapshot.signals],
            sessions=annotate_sessions(snapshot.sessions, now),
        )
        for snapshot in snapshots
    ]
    domain_groups = group_by_domain(scored)
    tier_counts = {tier: 0 for tier in TIER_RANGES}
    for signal in scored:
        tier_counts[signal.factors.get("priority_tier", "P3")] += 1
    mainline_count = sum(1 for s in scored if s.factors.get("is_mainline"))
    return {
        "generated_at": now_iso(),
        "user_profile": user_profile or {},
        "mainline": mainline.to_dict(),
        "mainline_summary": {
            "mainline_signal_count": mainline_count,
            "secondary_signal_count": len(scored) - mainline_count,
            "weighting_enabled": enabled,
            "quota": quota,
        },
        "tier_counts": tier_counts,
        "ranked_signals": scored,
        "domain_groups": domain_groups,
        "snapshots": rescored_snapshots,
        "all_sessions": annotate_sessions(all_sessions, now),
    }
