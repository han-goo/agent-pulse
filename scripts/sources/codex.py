"""Source for the OpenAI Codex CLI rollout files.

The first user turn in a rollout is normally an ``<environment_context>`` block,
not a real instruction. This source classifies such blocks as injected system
context and uses the first genuine user message as the conversation title,
which fixes the old bug where every session title started with
``<environment_context>``.
"""
from __future__ import annotations

from pathlib import Path

from core import compact, iter_jsonl, parse_ts
from models import (COVERAGE_FULL, KIND_ENV, KIND_ERROR, KIND_TEXT,
                    KIND_TOOL_CALL, KIND_TOOL_RESULT, ROLE_ASSISTANT,
                    ROLE_SYSTEM, ROLE_TOOL, ROLE_USER, Conversation)
from sources.base import SourceBase

ENV_PREFIX = "<environment_context>"


def _message_text(payload: dict) -> str:
    return " ".join(
        str(block.get("text", "")) for block in payload.get("content", [])
        if isinstance(block, dict)
    ).strip()


def _is_environment(text: str) -> bool:
    return text.lstrip().startswith(ENV_PREFIX)


class CodexSource(SourceBase):
    name = "codex"

    def parse(self, path: Path) -> list[Conversation]:
        if path.is_dir():
            out = []
            for candidate in sorted(path.rglob("*.jsonl")):
                out.extend(self._parse_file(candidate))
            return out
        return self._parse_file(path)

    def _parse_file(self, path: Path) -> list[Conversation]:
        cid = path.stem.replace("rollout-", "")
        cwd = None
        started = None
        last_active = None
        seq = 0
        messages = []
        title = ""

        for row in iter_jsonl(path):
            rtype = row.get("type")
            payload = row.get("payload")
            if not isinstance(payload, dict):
                continue
            ts = parse_ts(row.get("timestamp") or payload.get("timestamp"))
            if ts:
                started = started or ts
                last_active = ts

            if rtype == "session_meta":
                cwd = payload.get("cwd") or cwd
            elif rtype == "response_item":
                ptype = payload.get("type")
                if ptype == "message":
                    text = _message_text(payload)
                    role = payload.get("role")
                    if role == "user" and _is_environment(text):
                        messages.append(self.make_message(
                            cid, ROLE_SYSTEM, text, seq, ts, KIND_ENV,
                            ref=str(path), is_injected=True))
                        seq += 1
                    elif role == "user" and text:
                        title = title or text
                        messages.append(self.make_message(
                            cid, ROLE_USER, text, seq, ts, KIND_TEXT,
                            ref=str(path)))
                        seq += 1
                    elif role == "assistant" and text:
                        messages.append(self.make_message(
                            cid, ROLE_ASSISTANT, text, seq, ts, KIND_TEXT,
                            ref=str(path)))
                        seq += 1
                elif ptype == "function_call":
                    name = payload.get("name", "")
                    messages.append(self.make_message(
                        cid, ROLE_TOOL, compact(payload.get("arguments"), 300),
                        seq, ts, KIND_TOOL_CALL, tool_name=name, ref=str(path)))
                    seq += 1
                elif ptype == "function_call_output":
                    out = payload.get("output")
                    text = out if isinstance(out, str) else str(out)
                    messages.append(self.make_message(
                        cid, ROLE_TOOL, compact(text, 300), seq, ts,
                        KIND_TOOL_RESULT, ref=str(path)))
                    seq += 1
            elif rtype == "event_msg":
                etype = payload.get("type")
                if etype == "agent_message":
                    text = payload.get("message", "")
                    if text:
                        messages.append(self.make_message(
                            cid, ROLE_ASSISTANT, text, seq, ts, KIND_TEXT,
                            ref=str(path)))
                        seq += 1
                elif etype == "error":
                    text = payload.get("message") or payload.get("error") or "error"
                    messages.append(self.make_message(
                        cid, ROLE_TOOL, str(text), seq, ts, KIND_ERROR,
                        ref=str(path)))
                    seq += 1

        if not started:
            return []
        return [Conversation(
            id=cid, source=self.name, title=title or cid, cwd=cwd,
            started_at=started, last_active=last_active, messages=messages,
            coverage=COVERAGE_FULL,
        )]
