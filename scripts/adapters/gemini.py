"""Adapter for the Gemini CLI.

Gemini stores its data under ``~/.gemini``; the on-disk layout has changed
across releases, so this adapter is deliberately defensive: it discovers JSON
and JSONL files, extracts role/type turns and timestamps where present, and
falls back to file-level metadata signals otherwise.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .base import (Adapter, Session, Signal, TokenUsage, parse_ts, short,
                   stable_id)


def _turn_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(str(block.get("text") or block.get("content") or ""))
            elif isinstance(block, str):
                parts.append(block)
        return " ".join(p for p in parts if p)
    if isinstance(content, dict):
        return str(content.get("text") or content.get("content") or "")
    return ""


class GeminiAdapter(Adapter):
    name = "gemini"
    path_candidates = ["home/.gemini"]

    def collect(self, paths: list[Path], snapshot) -> None:
        cutoff = self.config.get("_cutoff_ts")
        root = paths[0]
        for candidate in root.rglob("*"):
            if not candidate.is_file() or candidate.suffix not in (".json", ".jsonl"):
                continue
            if cutoff and candidate.stat().st_mtime < cutoff:
                continue
            session = self._parse_file(candidate)
            if session is None:
                continue
            snapshot.sessions.append(session)
            snapshot.tokens.add(session.tokens)
            if session.status == "interrupted":
                snapshot.signals.append(Signal(
                    id=stable_id(self.name, "interrupted", session.id),
                    source=self.name, kind="interrupted_session",
                    title=f"中断的 Gemini 会话：{session.title or session.id}",
                    detail=session.last_error or "会话未正常结束",
                    path=session.file_path, cwd=session.cwd,
                    last_active=session.last_active,
                ))

    def _parse_file(self, path: Path) -> Session | None:
        rows: list[dict[str, Any]] = []
        try:
            text = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None
        if not text:
            return None
        try:
            if path.suffix == ".jsonl":
                rows = [json.loads(line) for line in text.splitlines() if line.strip()]
            else:
                loaded = json.loads(text)
                rows = loaded if isinstance(loaded, list) else [loaded]
        except json.JSONDecodeError:
            return None

        title = None
        cwd = None
        started = None
        last_active = None
        user_turns = 0
        assistant_turns = 0
        last_role = None
        last_error = None

        for row in rows:
            if not isinstance(row, dict):
                continue
            ts = parse_ts(row.get("timestamp") or row.get("time") or row.get("createdAt"))
            if ts:
                if not started:
                    started = ts
                last_active = ts
            cwd = row.get("cwd") or cwd
            role = str(row.get("role") or row.get("type") or "").lower()
            text_value = _turn_text(
                row.get("content") or row.get("message") or row.get("text")
            )
            if role in ("user", "human"):
                user_turns += 1
                last_role = "user"
                if title is None and text_value:
                    title = short(text_value, 120)
            elif role in ("model", "assistant", "gemini"):
                assistant_turns += 1
                last_role = "assistant"
            if row.get("error") or role == "error":
                last_error = short(row.get("error") or text_value)

        if not user_turns and not assistant_turns:
            return None
        status = "interrupted" if last_role == "user" or last_error else "completed"
        return Session(
            id=path.stem, source=self.name, cwd=cwd, title=title,
            started_at=started, last_active=last_active or started,
            message_count=assistant_turns, user_messages=user_turns,
            status=status, last_error=last_error,
            file_path=str(path), tokens=TokenUsage(),
        )
