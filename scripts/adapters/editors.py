"""Adapters for Electron-based editors: Cursor, Windsurf and VS Code.

These tools keep per-workspace state under ``<editor>/User/workspaceStorage``
and global state in ``globalStorage/state.vscdb`` (SQLite). Deep-parsing the
internal database is fragile across versions, so the adapter inventories the
workspaces, resolves their project folders and reports recent activity.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .base import Adapter, Session, Signal, parse_ts, short, stable_id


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
    if not latest:
        return None
    return datetime.fromtimestamp(latest, tz=timezone.utc).replace(microsecond=0).isoformat()


class ElectronEditorAdapter(Adapter):
    editor_name = "editor"

    def _workspace_cwd(self, workspace_dir: Path) -> str | None:
        ws_file = workspace_dir / "workspace.json"
        if not ws_file.exists():
            return None
        try:
            data = json.loads(ws_file.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            return None
        target = data.get("folder") or data.get("workspace")
        if isinstance(target, str):
            return target.replace("file://", "")
        if isinstance(target, dict):
            return str(target.get("uri", "")).replace("file://", "") or None
        return None

    def _read_vscdb_summary(self, db_path: Path) -> str | None:
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                keys = [
                    row[0] for row in con.execute(
                        "SELECT key FROM ItemTable WHERE key LIKE '%chat%' "
                        "OR key LIKE '%composer%' OR key LIKE '%agent%' LIMIT 20"
                    )
                ]
            finally:
                con.close()
        except (sqlite3.Error, OSError):
            return None
        return ", ".join(keys) if keys else None

    def collect(self, paths: list[Path], snapshot) -> None:
        user_dir = paths[0]
        storage = user_dir / "workspaceStorage"
        if storage.is_dir():
            for workspace_dir in sorted(storage.iterdir()):
                if not workspace_dir.is_dir():
                    continue
                cwd = self._workspace_cwd(workspace_dir)
                last_active = _dir_mtime(workspace_dir)
                title = Path(cwd).name if cwd else workspace_dir.name
                snapshot.sessions.append(Session(
                    id=workspace_dir.name, source=self.name, cwd=cwd,
                    title=title, last_active=last_active,
                    status="active" if last_active else "unknown",
                    file_path=str(workspace_dir),
                ))
        db_path = user_dir / "globalStorage" / "state.vscdb"
        if db_path.exists():
            summary = self._read_vscdb_summary(db_path)
            if summary:
                snapshot.signals.append(Signal(
                    id=stable_id(self.name, "vscdb", db_path),
                    source=self.name, kind="personal_note",
                    title=f"{self.editor_name} 里留有未收尾的聊天/工作记录",
                    detail=short(summary, 200),
                    path=str(db_path),
                ))


class CursorAdapter(ElectronEditorAdapter):
    name = "cursor"
    editor_name = "Cursor"
    path_candidates = ["appdata/Cursor/User", "config/Cursor/User"]


class WindsurfAdapter(ElectronEditorAdapter):
    name = "windsurf"
    editor_name = "Windsurf"
    path_candidates = ["appdata/Windsurf/User", "config/Windsurf/User"]


class VSCodeAdapter(ElectronEditorAdapter):
    name = "vscode"
    editor_name = "VS Code"
    path_candidates = ["appdata/Code/User", "config/Code/User"]
