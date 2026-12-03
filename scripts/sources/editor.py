"""Sources for Electron editors (VS Code, Cursor, Windsurf).

The workspace storage reliably maps workspace folders to recent activity, but
the chat content lives inside internal SQLite databases we do not deep-parse,
so these conversations are explicitly marked index-only and never counted as
full message coverage.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from core import parse_ts
from models import COVERAGE_INDEX, Conversation
from sources.base import SourceBase


def _dir_mtime(path: Path) -> str | None:
    latest = 0.0
    try:
        for child in path.rglob("*"):
            try:
                latest = max(latest, child.stat().st_mtime)
            except OSError:
                continue
    except OSError:
        return None
    return parse_ts(latest) if latest else None


def _workspace_cwd(ws_dir: Path) -> str | None:
    ws_file = ws_dir / "workspace.json"
    if not ws_file.exists():
        return None
    try:
        data = json.loads(ws_file.read_text(encoding="utf-8", errors="replace"))
    except (json.JSONDecodeError, OSError):
        return None
    target = data.get("folder") or data.get("workspace")
    if isinstance(target, str):
        return target.replace("file://", "")
    if isinstance(target, dict):
        return str(target.get("uri", "")).replace("file://", "") or None
    return None


class EditorSource(SourceBase):
    name = "editor"

    def parse(self, path: Path) -> list[Conversation]:
        storage = path / "workspaceStorage"
        if not storage.is_dir():
            return []
        out = []
        for ws_dir in sorted(storage.iterdir()):
            if not ws_dir.is_dir():
                continue
            cwd = _workspace_cwd(ws_dir)
            last_active = _dir_mtime(ws_dir)
            title = Path(cwd).name if cwd else ws_dir.name
            out.append(Conversation(
                id=ws_dir.name, source=self.name, title=title, cwd=cwd,
                last_active=last_active, coverage=COVERAGE_INDEX,
                notes=["仅工作区索引，未解析聊天正文"],
            ))
        return out
