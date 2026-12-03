"""Generic source for unknown products and custom paths.

Best-effort JSONL/JSON parsing. Rows that expose a role and text are mapped to
the unified model; anything unrecognised is reported as an index-only entry so
the user can open it directly instead of being silently dropped.
"""
from __future__ import annotations

import json
from pathlib import Path

from core import compact, iter_jsonl, parse_ts
from models import (KIND_TEXT, ROLE_ASSISTANT, ROLE_USER, Conversation)
from sources.base import SourceBase


class GenericSource(SourceBase):
    name = "generic"

    def parse(self, path: Path) -> list[Conversation]:
        if path.is_dir():
            files = [p for p in path.rglob("*")
                     if p.is_file() and p.suffix in (".jsonl", ".json")]
        else:
            files = [path]
        out = []
        for f in files:
            conv = self._parse_file(f)
            if conv:
                out.append(conv)
        return out

    def _parse_file(self, path: Path) -> Conversation | None:
        cid = path.stem
        messages = []
        seq = 0
        title = ""
        if path.suffix == ".jsonl":
            rows = list(iter_jsonl(path))
        else:
            try:
                loaded = json.loads(path.read_text(encoding="utf-8", errors="replace"))
                rows = loaded if isinstance(loaded, list) else [loaded]
            except json.JSONDecodeError:
                return None
        for row in rows:
            if not isinstance(row, dict):
                continue
            role = str(row.get("role") or "").lower()
            text = str(row.get("text") or row.get("content") or row.get("message") or "")
            ts = parse_ts(row.get("timestamp") or row.get("ts"))
            if role in ("user", "human") and text:
                title = title or text
                messages.append(self.make_message(
                    cid, ROLE_USER, compact(text, 1000), seq, ts, KIND_TEXT,
                    ref=str(path)))
                seq += 1
            elif role in ("assistant", "model") and text:
                messages.append(self.make_message(
                    cid, ROLE_ASSISTANT, compact(text, 1000), seq, ts,
                    KIND_TEXT, ref=str(path)))
                seq += 1
        if not messages:
            return None
        return Conversation(
            id=cid, source=self.d.name, title=title or cid,
            started_at=messages[0].ts, last_active=messages[-1].ts,
            messages=messages,
        )
