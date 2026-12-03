"""Source for Claude Code JSONL transcripts under ``~/.claude/projects``."""
from __future__ import annotations

from pathlib import Path

from core import compact, iter_jsonl, parse_ts
from models import (KIND_TEXT, KIND_TOOL_CALL, KIND_TOOL_RESULT, ROLE_ASSISTANT,
                    ROLE_SUBAGENT, ROLE_SYSTEM, ROLE_USER, Conversation)
from sources.base import SourceBase


def _blocks(content):
    if isinstance(content, str):
        return [("text", "", content)]
    out = []
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "text":
            out.append(("text", "", str(block.get("text", ""))))
        elif btype == "tool_use":
            out.append(("tool_call", block.get("name", ""),
                        compact(block.get("input"), 200)))
        elif btype == "tool_result":
            inner = block.get("content")
            text = inner if isinstance(inner, str) else json_text(inner)
            out.append(("tool_result", "", str(text)))
    return out


def json_text(inner) -> str:
    return " ".join(
        str(b.get("text", "")) for b in inner
        if isinstance(b, dict) and b.get("type") == "text")


class ClaudeCodeSource(SourceBase):
    name = "claude-code"

    def parse(self, path: Path) -> list[Conversation]:
        if path.is_dir():
            out = []
            for candidate in sorted(path.rglob("*.jsonl")):
                out.extend(self._parse_file(candidate))
            return out
        return self._parse_file(path)

    def _parse_file(self, path: Path) -> list[Conversation]:
        cid = path.stem
        cwd = started = last_active = None
        title = ""
        seq = 0
        messages = []

        for row in iter_jsonl(path):
            rtype = row.get("type")
            if rtype not in ("user", "assistant", "system"):
                continue
            ts = parse_ts(row.get("timestamp"))
            if ts:
                started = started or ts
                last_active = ts
            cwd = row.get("cwd") or cwd
            message = row.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            side = bool(row.get("isSidechain", False))

            if rtype == "system":
                messages.append(self.make_message(
                    cid, ROLE_SYSTEM, compact(content, 400), seq, ts,
                    is_injected=True, ref=str(path)))
                seq += 1
                continue

            role = ROLE_SUBAGENT if side else (
                ROLE_ASSISTANT if rtype == "assistant" else ROLE_USER)
            for kind, tool, text in _blocks(content):
                if not text:
                    continue
                mapped = (KIND_TOOL_CALL if kind == "tool_call"
                          else KIND_TOOL_RESULT if kind == "tool_result"
                          else KIND_TEXT)
                if role == ROLE_USER and not title and kind == "text":
                    title = text
                messages.append(self.make_message(
                    cid, role, text, seq, ts, mapped, tool_name=tool,
                    ref=str(path), is_injected=side))
                seq += 1

        if not started:
            return []
        return [Conversation(
            id=cid, source=self.name, title=title or cid, cwd=cwd,
            started_at=started, last_active=last_active, messages=messages,
        )]
