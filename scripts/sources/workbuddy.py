"""Source for WorkBuddy.

WorkBuddy keeps full message content in the cloud; the local database stores
per-session metadata (real title, status, cwd, model, timestamps) while the
``traces`` directory holds OpenTelemetry-style generation spans whose
``toolOutput`` contains assistant text. We therefore recover real titles and
status for every session and attach whatever assistant output the traces
provide, marking coverage as partial rather than pretending full content.
"""
from __future__ import annotations

import json
from pathlib import Path

from core import compact, iter_jsonl, parse_ts
from models import (COVERAGE_PARTIAL, KIND_TEXT, ROLE_ASSISTANT,
                    ROLE_USER, Conversation)
from sources.base import SourceBase


def _assistant_text(tool_output: str) -> str:
    try:
        payload = json.loads(tool_output)
    except (json.JSONDecodeError, TypeError):
        return ""
    texts = []
    for item in payload if isinstance(payload, list) else [payload]:
        choices = item.get("choices") or []
        for choice in choices:
            msg = choice.get("message") or {}
            if msg.get("content"):
                texts.append(str(msg["content"]))
    return "\n".join(texts).strip()


class WorkBuddySource(SourceBase):
    name = "workbuddy"

    def read(self) -> list:
        db_path = next((Path(p) for p in self.d.storage_paths
                        if Path(p).is_file() and Path(p).name.endswith(".db")), None)
        traces_dir = next((Path(p) for p in self.d.storage_paths
                          if Path(p).is_dir() and Path(p).name == "traces"), None)
        conversations = self.parse_db(db_path) if db_path else []
        trace_texts = self.parse_traces(traces_dir) if traces_dir else []
        self._attach(conversations, trace_texts)
        return conversations

    def parse_db(self, path: Path) -> list[Conversation]:
        import sqlite3
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        rows = con.execute(
            "SELECT id, title, custom_title, cwd, status, created_at, updated_at, "
            "model, mode FROM sessions WHERE deleted_at IS NULL ORDER BY updated_at"
        ).fetchall()
        out = []
        for sid, title, custom, cwd, status, created, updated, model, mode in rows:
            out.append(Conversation(
                id=sid, source=self.name, title=custom or title or sid, cwd=cwd,
                started_at=parse_ts(created), last_active=parse_ts(updated),
                coverage=COVERAGE_PARTIAL, status=status or "unknown",
                notes=[f"model={model}", f"mode={mode}"],
            ))
        con.close()
        return out

    def parse_traces(self, traces_dir: Path) -> list:
        recovered = []
        for tf in traces_dir.rglob("*.jsonl"):
            for row in iter_jsonl(tf):
                if row.get("type") != "span_end":
                    continue
                span = row.get("span") or {}
                if span.get("type") != "generation":
                    continue
                text = _assistant_text(span.get("toolOutput", ""))
                ts = span.get("endedAt")
                if text:
                    recovered.append((ts, compact(text, 600)))
        recovered.sort(key=lambda x: x[0] or "")
        return recovered

    def _attach(self, conversations: list, trace_texts: list) -> None:
        for conv in conversations:
            seq = 0
            for ts, text in trace_texts:
                if ts and conv.started_at and conv.last_active:
                    if conv.started_at <= ts <= conv.last_active:
                        conv.messages.append(self.make_message(
                            conv.id, ROLE_ASSISTANT, text, seq,
                            parse_ts(ts), KIND_TEXT))
                        seq += 1
            if not conv.messages:
                conv.notes.append("本地仅存元数据，完整正文需官方导出")
