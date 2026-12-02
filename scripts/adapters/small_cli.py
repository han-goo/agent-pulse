"""Adapters for smaller CLI agents: Aider, Continue, Crush and OpenCode.

These tools expose comparatively simple on-disk state (input histories, JSON
session folders, storage directories), so the adapters stay lightweight and
degrade to file-level activity signals when the internal format is unknown.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .base import Adapter, Session, Signal, parse_ts, short, stable_id


def _mtime_iso(path: Path) -> str:
    return datetime.fromtimestamp(
        path.stat().st_mtime, tz=timezone.utc
    ).replace(microsecond=0).isoformat()


class HistoryFileAdapter(Adapter):
    """Base for agents that keep a plain-text input/chat history file."""

    history_names: list[str] = []

    def collect(self, paths: list[Path], snapshot) -> None:
        cutoff = self.config.get("_cutoff_ts")
        for root in paths:
            for name in self.history_names:
                history = root / name
                if not history.is_file():
                    continue
                if cutoff and history.stat().st_mtime < cutoff:
                    continue
                lines = [
                    line.strip()
                    for line in history.read_text(
                        encoding="utf-8", errors="replace"
                    ).splitlines()
                    if line.strip()
                ]
                if not lines:
                    continue
                snapshot.sessions.append(Session(
                    id=stable_id(self.name, str(history)),
                    source=self.name, title=short(lines[-1], 120),
                    last_active=_mtime_iso(history),
                    user_messages=len(lines), status="active",
                    file_path=str(history),
                ))


class AiderAdapter(HistoryFileAdapter):
    name = "aider"
    history_names = [".aider.input.history", "input.history", "chat-history"]
    path_candidates = ["home/.aider", "home"]


class CrushAdapter(HistoryFileAdapter):
    name = "crush"
    history_names = ["history", "history.jsonl", "input.history"]
    path_candidates = ["config/crush", "share/crush", "home/.crush"]


class ContinueAdapter(Adapter):
    name = "continue"
    path_candidates = ["home/.continue/sessions", "home/.continue"]

    def collect(self, paths: list[Path], snapshot) -> None:
        cutoff = self.config.get("_cutoff_ts")
        for session_file in paths[0].rglob("*.json"):
            if cutoff and session_file.stat().st_mtime < cutoff:
                continue
            try:
                data = json.loads(session_file.read_text(
                    encoding="utf-8", errors="replace"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            history = data.get("history") or []
            title = None
            user_turns = 0
            last_role = None
            for entry in history:
                if not isinstance(entry, dict):
                    continue
                role = entry.get("role")
                if role == "user":
                    user_turns += 1
                    last_role = "user"
                    if title is None:
                        title = short(entry.get("message"), 120)
                elif role == "assistant":
                    last_role = "assistant"
            snapshot.sessions.append(Session(
                id=str(data.get("sessionId") or session_file.stem),
                source=self.name, title=title,
                started_at=parse_ts(data.get("createdAt")),
                last_active=_mtime_iso(session_file),
                user_messages=user_turns,
                status="interrupted" if last_role == "user" else "completed",
                file_path=str(session_file),
            ))


class OpenCodeAdapter(Adapter):
    name = "opencode"
    path_candidates = [
        "share/opencode", "home/.opencode",
        "localappdata/opencode", "appdata/opencode",
    ]

    def collect(self, paths: list[Path], snapshot) -> None:
        cutoff = self.config.get("_cutoff_ts")
        for root in paths:
            for entry in root.rglob("*"):
                if not entry.is_file() or entry.suffix not in (".json", ".jsonl"):
                    continue
                if cutoff and entry.stat().st_mtime < cutoff:
                    continue
                snapshot.sessions.append(Session(
                    id=stable_id(self.name, str(entry)),
                    source=self.name, title=entry.stem,
                    last_active=_mtime_iso(entry),
                    status="unknown", file_path=str(entry),
                ))
            # Storage present but no parseable files: still report the source.
            if not snapshot.sessions and root.exists():
                snapshot.signals.append(Signal(
                    id=stable_id(self.name, "storage", str(root)),
                    source=self.name, kind="personal_note",
                    title="OpenCode 本地存储存在（内部格式未解析）",
                    path=str(root),
                ))
