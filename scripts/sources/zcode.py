"""Source for ZCode.

The ``tasks-index.sqlite`` database stores one row per task with a real title,
status, project root and ``searchable_text`` containing the user's prompt. Each
task becomes a conversation whose first user message is that prompt.
"""
from __future__ import annotations

from pathlib import Path

from core import parse_ts
from models import (COVERAGE_FULL, KIND_TEXT, ROLE_USER, Conversation)
from sources.base import SourceBase


class ZCodeSource(SourceBase):
    name = "zcode"

    def parse(self, path: Path) -> list[Conversation]:
        import sqlite3
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        rows = con.execute(
            "SELECT task_id, title, task_status, searchable_text, root_path, "
            "created_at, updated_at, cli_last_outcome FROM tasks "
            "WHERE COALESCE(deleted, 0) = 0 ORDER BY updated_at"
        ).fetchall()
        out = []
        for tid, title, status, searchable, root, created, updated, outcome in rows:
            messages = []
            if searchable:
                messages.append(self.make_message(
                    tid, ROLE_USER, searchable, 0, parse_ts(created), KIND_TEXT,
                    ref=str(path)))
            if messages:
                out.append(Conversation(
                    id=tid, source=self.name, title=title or tid, cwd=root,
                    started_at=parse_ts(created), last_active=parse_ts(updated),
                    messages=messages, coverage=COVERAGE_FULL,
                    status=status or outcome or "unknown",
                ))
        con.close()
        return out
