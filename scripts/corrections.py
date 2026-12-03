"""User corrections stored locally.

The user can mark a goal as completed, two projects as unrelated, or a goal as
no longer important. Corrections live in a local JSON file (never pushed) and
are applied on the next run: rejected goals are suppressed from recommendations
and completed goals are not re-suggested as open work.
"""
from __future__ import annotations

import json
from pathlib import Path

from core import now_iso, stable_id
from models import WORK_DURABLE, WORK_GIG, Correction, GoalThread

VALID_TYPES = ("completed", "unrelated", "not_important", "custom",
               "mark_gig", "mark_durable")


def default_path() -> Path:
    from core import data_dirs
    base = data_dirs()["config"] / "agent-pulse"
    return base / "corrections.json"


def load(path: str | Path | None = None) -> list[Correction]:
    path = Path(path) if path else default_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    out = []
    for item in data.get("corrections", []):
        out.append(Correction(
            id=item.get("id", ""), type=item.get("type", "custom"),
            target=item.get("target", ""), note=item.get("note", ""),
            ts=item.get("ts", "")))
    return out


def add(correction_type: str, target: str, note: str = "",
        path: str | Path | None = None) -> Correction:
    if correction_type not in VALID_TYPES:
        raise ValueError(f"unknown correction type: {correction_type}")
    path = Path(path) if path else default_path()
    corrections = load(path)
    correction = Correction(
        id=stable_id("corr", target, correction_type),
        type=correction_type, target=target, note=note, ts=now_iso())
    corrections = [c for c in corrections
                   if not (c.target == target and c.type == correction_type)]
    corrections.append(correction)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"corrections": [c.__dict__ for c in corrections]},
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    return correction


def apply_to_threads(threads: list[GoalThread],
                     corrections: list[Correction]) -> list[GoalThread]:
    for thread in threads:
        for correction in corrections:
            if correction.target not in (thread.id, thread.title):
                continue
            if correction.type == "completed":
                thread.status = "delivered"
                thread.facts.append("用户更正：此事已完成")
            elif correction.type == "not_important":
                thread.facts.append("用户更正：此目标当前不重要")
            elif correction.type == "unrelated":
                thread.merge_notes.append("用户更正：相关会话可能不应合并")
            elif correction.type == "mark_gig":
                thread.work_kind = WORK_GIG
                thread.facts.append("用户更正：判定为一次性计件/问答，移出主清单")
            elif correction.type == "mark_durable":
                thread.work_kind = WORK_DURABLE
                thread.facts.append("用户更正：判定为持续可复用目标，纳入主清单")
    return threads
