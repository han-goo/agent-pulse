"""Source for the Gemini CLI (defensive JSON/JSONL parsing under ~/.gemini)."""
from __future__ import annotations

import json
from pathlib import Path

from core import compact, parse_ts
from models import (KIND_ERROR, KIND_TEXT, ROLE_ASSISTANT, ROLE_USER,
                    Conversation)
from sources.base import SourceBase


def _turn_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            str(b.get("text") or b.get("content") or "") for b in content
            if isinstance(b, dict))
    if isinstance(content, dict):
        return str(content.get("text") or content.get("content") or "")
    return ""


class GeminiSource(SourceBase):
    name = "gemini"

    def parse(self, path: Path) -> list[Conversation]:
        if path.is_dir():
            out = []
            for candidate in sorted(path.rglob("*")):
                if candidate.is_file() and candidate.suffix in (".json", ".jsonl"):
                    out.extend(self._parse_file(candidate))
            return out
        return self._parse_file(path)

    def _parse_file(self, path: Path) -> list[Conversation]:
        if path.suffix not in (".json", ".jsonl"):
            return []
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        if not text:
            return []
        try:
            if path.suffix == ".jsonl":
                rows = [json.loads(line) for line in text.splitlines() if line.strip()]
            else:
                loaded = json.loads(text)
                rows = loaded if isinstance(loaded, list) else [loaded]
        except json.JSONDecodeError:
            return []

        messages = []
        title = ""
        seq = 0
        for row in rows:
            if not isinstance(row, dict):
                continue
            ts = parse_ts(row.get("timestamp") or row.get("time") or row.get("createdAt"))
            role = str(row.get("role") or row.get("type") or "").lower()
            content = _turn_text(row.get("content") or row.get("message") or row.get("text"))
            if role in ("user", "human") and content:
                title = title or content
                messages.append(self.make_message(
                    path.stem, ROLE_USER, content, seq, ts, KIND_TEXT,
                    ref=str(path)))
                seq += 1
            elif role in ("model", "assistant", "gemini") and content:
                messages.append(self.make_message(
                    path.stem, ROLE_ASSISTANT, content, seq, ts, KIND_TEXT,
                    ref=str(path)))
                seq += 1
            elif row.get("error"):
                messages.append(self.make_message(
                    path.stem, ROLE_ASSISTANT, str(row.get("error")), seq,
                    ts, KIND_ERROR, ref=str(path)))
                seq += 1
        if not messages:
            return []
        return [Conversation(
            id=path.stem, source=self.name, title=title or path.stem,
            started_at=messages[0].ts, last_active=messages[-1].ts,
            messages=messages,
        )]
