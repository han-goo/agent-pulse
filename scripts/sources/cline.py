"""Source for Cline-style task folders (Cline, Roo Code).

Each task folder contains a ``task.md`` transcript and usually a structured
``ui_messages.json``. We prefer the structured messages when present and fall
back to the task markdown otherwise, skipping system/heading lines when
choosing the title.
"""
from __future__ import annotations

import json
from pathlib import Path

from core import compact, parse_ts
from models import (KIND_TEXT, ROLE_ASSISTANT, ROLE_USER, Conversation)
from sources.base import SourceBase


def _first_meaningful_line(text: str) -> str:
    for line in text.splitlines():
        clean = line.strip().lstrip("#").strip()
        if clean and not clean.startswith(
                ("---", "Act as", "===", "<environment")):
            return compact(clean, 160)
    return ""


class ClineSource(SourceBase):
    name = "cline"

    def parse(self, path: Path) -> list[Conversation]:
        root = path / "tasks" if (path / "tasks").is_dir() else path
        out = []
        for task_dir in root.iterdir():
            if not task_dir.is_dir():
                continue
            task_md = task_dir / "task.md"
            if not task_md.exists():
                continue
            md_text = task_md.read_text(encoding="utf-8", errors="replace")
            title = _first_meaningful_line(md_text) or task_dir.name
            messages = []
            ui = task_dir / "ui_messages.json"
            if ui.exists():
                try:
                    data = json.loads(ui.read_text(encoding="utf-8", errors="replace"))
                    for seq, item in enumerate(data):
                        role = item.get("role")
                        content = item.get("content") or item.get("text") or ""
                        if role in ("user", "assistant") and content:
                            norm = ROLE_ASSISTANT if role == "assistant" else ROLE_USER
                            messages.append(self.make_message(
                                task_dir.name, norm, compact(content, 1000),
                                seq, parse_ts(item.get("ts")), KIND_TEXT,
                                ref=str(ui)))
                except (json.JSONDecodeError, OSError):
                    messages = []
            if not messages:
                messages.append(self.make_message(
                    task_dir.name, ROLE_USER, compact(md_text, 2000), 0,
                    ref=str(task_md)))
            out.append(Conversation(
                id=task_dir.name, source=self.name, title=title,
                last_active=parse_ts(task_md.stat().st_mtime),
                messages=messages,
            ))
        return out
