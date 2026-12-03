"""Source for Cherry Studio.

Cherry Studio keeps conversations in a single SQLite database: ``topic`` rows
group ``message`` rows, and each message stores ``data`` as JSON with a list of
``parts`` (text or ``data-error"). Only text parts represent real content;
stream errors are surfaced as errors rather than treated as deliverables.
"""
from __future__ import annotations

import json
from pathlib import Path

from core import open_sqlite_ro, parse_ts
from models import (COVERAGE_FULL, KIND_ERROR, KIND_TEXT, ROLE_ASSISTANT,
                    ROLE_USER, Conversation)
from sources.base import SourceBase


def _parts(data: str | None) -> list[tuple[str, str]]:
    if not data:
        return []
    try:
        parsed = json.loads(data)
    except (json.JSONDecodeError, TypeError):
        return [("text", str(data))]
    out: list[tuple[str, str]] = []
    for part in parsed.get("parts", []):
        if not isinstance(part, dict):
            continue
        ptype = part.get("type")
        if ptype == "text":
            out.append(("text", str(part.get("text", ""))))
        elif ptype == "data-error":
            info = part.get("data") or {}
            out.append(("error", str(info.get("message", "stream error"))))
    return out


class CherryStudioSource(SourceBase):
    name = "cherrystudio"

    def parse(self, path: Path) -> list[Conversation]:
        con = open_sqlite_ro(path)
        topics = con.execute(
            "SELECT id, name, created_at, updated_at FROM topic "
            "WHERE deleted_at IS NULL ORDER BY created_at"
        ).fetchall()
        result: list[Conversation] = []
        for topic_id, name, created, updated in topics:
            rows = con.execute(
                "SELECT role, data, created_at, id FROM message "
                "WHERE topic_id=? AND deleted_at IS NULL ORDER BY created_at",
                (topic_id,),
            ).fetchall()
            messages = []
            seq = 0
            for role, data, mcreated, mid in rows:
                ts = parse_ts(mcreated)
                norm_role = ROLE_ASSISTANT if role == "assistant" else ROLE_USER
                for ptype, text in _parts(data):
                    if not text:
                        continue
                    kind = KIND_ERROR if ptype == "error" else KIND_TEXT
                    messages.append(self.make_message(
                        topic_id, norm_role, text, seq, ts, kind,
                        ref=f"{path}#message/{mid}"))
                    seq += 1
            if messages:
                result.append(Conversation(
                    id=topic_id, source=self.name, title=name or topic_id,
                    started_at=parse_ts(created), last_active=parse_ts(updated),
                    messages=messages, coverage=COVERAGE_FULL,
                ))
        con.close()
        return result
