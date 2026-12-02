"""Adapter for the OpenAI Codex CLI.

Rollout files live under ``~/.codex/sessions`` (date-partitioned JSONL).
Row payload types include ``session_meta``, ``response_item`` (messages and
tool calls), ``event_msg`` (agent messages, errors, token counts).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import (Adapter, Session, Signal, TokenUsage, iter_jsonl,
                   parse_ts, short, stable_id)


class CodexAdapter(Adapter):
    name = "codex"
    path_candidates = ["home/.codex/sessions"]

    def collect(self, paths: list[Path], snapshot) -> None:
        cutoff = self.config.get("_cutoff_ts")
        for rollout in paths[0].rglob("*.jsonl"):
            if cutoff and rollout.stat().st_mtime < cutoff:
                continue
            session = self._parse_rollout(rollout)
            if session is None:
                continue
            snapshot.sessions.append(session)
            snapshot.tokens.add(session.tokens)
            self._emit_signals(session, snapshot)

    def _parse_rollout(self, path: Path) -> Session | None:
        sid = path.stem.replace("rollout-", "")
        cwd = None
        title = None
        started = None
        last_active = None
        user_turns = 0
        assistant_turns = 0
        tokens = TokenUsage()
        last_error = None
        last_role = None

        for row in iter_jsonl(path):
            rtype = row.get("type")
            payload = row.get("payload")
            if not isinstance(payload, dict):
                continue
            ts = parse_ts(row.get("timestamp") or payload.get("timestamp"))
            if ts:
                if not started:
                    started = ts
                last_active = ts

            if rtype == "session_meta":
                cwd = payload.get("cwd") or cwd
                if not started:
                    started = parse_ts(payload.get("timestamp"))
            elif rtype == "response_item":
                ptype = payload.get("type")
                if ptype == "message":
                    role = payload.get("role")
                    text = " ".join(
                        str(b.get("text", ""))
                        for b in payload.get("content", [])
                        if isinstance(b, dict)
                    ).strip()
                    if role == "user":
                        user_turns += 1
                        last_role = "user"
                        if title is None and text:
                            title = short(text, 120)
                    elif role == "assistant":
                        assistant_turns += 1
                        last_role = "assistant"
                elif ptype == "function_call_output":
                    output = payload.get("output")
                    if isinstance(output, str) and '"error"' in output:
                        last_error = short(output)
            elif rtype == "event_msg":
                etype = payload.get("type")
                if etype == "agent_message":
                    assistant_turns += 1
                    last_role = "assistant"
                elif etype == "error":
                    last_error = short(payload.get("message") or payload.get("error"))
                elif etype == "token_count":
                    info = payload.get("info") or {}
                    usage = info.get("total_token_usage") or {}
                    tokens.input = int(usage.get("input_tokens", tokens.input) or 0)
                    tokens.output = int(usage.get("output_tokens", tokens.output) or 0)
                    tokens.cache_read = int(
                        usage.get("cached_tokens", tokens.cache_read) or 0
                    )

        if not started:
            return None
        status = "interrupted" if last_role == "user" or last_error else "completed"
        return Session(
            id=sid, source=self.name, cwd=cwd, title=title,
            started_at=started, last_active=last_active,
            message_count=assistant_turns, user_messages=user_turns,
            status=status, tokens=tokens, last_error=last_error,
            file_path=str(path),
        )

    def _emit_signals(self, session: Session, snapshot) -> None:
        if session.status == "interrupted":
            snapshot.signals.append(Signal(
                id=stable_id(self.name, "abandoned", session.id),
                source=self.name, kind="abandoned_goal",
                title=f"搁置的目标：{session.title or session.id}",
                detail=session.last_error or "你开过这个头，但任务没有完成",
                path=session.file_path, cwd=session.cwd,
                last_active=session.last_active,
                factors={"user_turns": session.user_turns},
            ))
