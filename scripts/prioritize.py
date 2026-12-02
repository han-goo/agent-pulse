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


def _tier(score: float) -> str:
    for tier, (low, high) in TIER_RANGES.items():
        if low <= score <= high:
            return tier
    return "P3"


def score_signals(signals: list[Signal], now: datetime | None = None
                  ) -> list[Signal]:
    now = now or datetime.now(timezone.utc)
    scored: list[Signal] = []
    for signal in signals:
        hours = _hours_since(signal.last_active, now)
        factors = dict(signal.factors or {})
        factors["hours_since_active"] = round(hours, 1) if hours is not None else None
        factors["domain"] = DOMAIN_BY_KIND.get(signal.kind, "生活管理")
        # Stagnation and deadline urgency are driven by their own factors;
        # generic recency penalties do not apply to them.
        recency = (
            0.0
            if signal.kind in ("stagnation", "life_admin_deadline")
            else _recency_adjustment(hours)
        )
        score = (
            BASE_SCORE.get(signal.kind, 30.0)
            + recency
            + _factor_adjustment(signal)
        )
        score = max(0.0, min(100.0, score))
        factors["priority_tier"] = _tier(score)
        scored.append(replace(signal, raw_score=round(score, 1), factors=factors))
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
                 user_profile: dict | None = None) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    all_signals: list[Signal] = []
    all_sessions: list[Session] = []
    for snapshot in snapshots:
        all_signals.extend(snapshot.signals)
        all_sessions.extend(snapshot.sessions)
    scored = score_signals(all_signals, now)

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
    return {
        "generated_at": now_iso(),
        "user_profile": user_profile or {},
        "tier_counts": tier_counts,
        "ranked_signals": scored,
        "domain_groups": domain_groups,
        "snapshots": rescored_snapshots,
        "all_sessions": annotate_sessions(all_sessions, now),
    }
