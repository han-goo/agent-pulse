"""User profile: who the person is, used to judge one-off queries.

The profile carries only the dimensions that affect the coaching logic and
never hard-codes private data. Defaults are neutral. A local ``profile.json``
(never pushed) can override them. The user's parallel workload tunes the
staleness threshold and weight cap: a person who runs many projects at once is
more likely to have isolated single-turn questions that are not real goals.
"""
from __future__ import annotations

import json
from pathlib import Path

from models import UserProfile

# workload -> (stale days before a closed query is "one-off", weight cap)
WORKLOAD_RULES = {
    "high": (21, 0.25),
    "medium": (30, 0.3),
    "low": (45, 0.35),
}


def default_path() -> Path:
    from core import data_dirs
    base = data_dirs()["config"] / "agent-pulse"
    return base / "profile.json"


def default_profile() -> UserProfile:
    stale, cap = WORKLOAD_RULES["medium"]
    return UserProfile(parallel_workload="medium",
                       one_shot_stale_days=stale, one_shot_weight=cap)


def load(path: str | Path | None = None) -> UserProfile:
    path = Path(path) if path else default_path()
    data: dict = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            data = {}

    workload = data.get("parallel_workload", "medium")
    if workload not in WORKLOAD_RULES:
        workload = "medium"
    stale, cap = WORKLOAD_RULES[workload]
    profile = UserProfile(
        roles=list(data.get("roles", [])),
        parallel_workload=workload,
        one_shot_stale_days=int(data.get("one_shot_stale_days", stale)),
        one_shot_weight=float(data.get("one_shot_weight", cap)),
        notes=data.get("notes", ""),
    )
    return profile


def save(profile: UserProfile, path: str | Path | None = None) -> Path:
    path = Path(path) if path else default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "roles": profile.roles,
        "parallel_workload": profile.parallel_workload,
        "one_shot_stale_days": profile.one_shot_stale_days,
        "one_shot_weight": profile.one_shot_weight,
        "notes": profile.notes,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path
