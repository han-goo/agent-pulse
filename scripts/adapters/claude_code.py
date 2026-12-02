"""Adapter for Claude Code (https://claude.com/claude-code).

Reads the JSONL session transcripts under ``~/.claude/projects``. Each row
carries ``type`` (user/assistant/system), ``timestamp``, ``cwd`` and, for
assistant turns, a ``usage`` block with token counters.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import (Adapter, Session, Signal, TokenUsage, iter_jsonl,
                   parse_ts, short, stable_id)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif block.get("type") == "tool_result":
                inner = block.get("content")
                if isinstance(inner, str):
                    parts.append(inner)
                elif isinstance(inner, list):
                    parts.extend(
                        str(b.get("text", "")) for b in inner
                        if isinstance(b, dict) and b.get("type") == "text"
                    )
        return " ".join(p for p in parts if p)
    return ""


def _has_error(content: Any) -> bool:
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("is_error"):
                return True
    return False


class ClaudeCodeAdapter(Adapter):
    name = "claude_code"
    path_candidates = ["home/.claude/projects"]

    def collect(self, paths: list[Path], snapshot) -> None:
        cutoff = self.config.get("_cutoff_ts")
        for transcript in paths[0].rglob("*.jsonl"):
            if cutoff and transcript.stat().st_mtime < cutoff:
                continue
            session = self._parse_transcript(transcript)
            if session is None:
                continue
            snapshot.sessions.append(session)
            snapshot.tokens.add(session.tokens)
            self._emit_signals(session, snapshot)

    def _parse_transcript(self, path: Path) -> Session | None:
        sid = path.stem
        cwd = None
        title = None
        started = None
        last_active = None
        messages = 0
        user_turns = 0
        tokens = TokenUsage()
        pending = total = 0
        last_error = None
        last_row_type = None
        last_sidechain = False

        for row in iter_jsonl(path):
            rtype = row.get("type")
            if rtype not in ("user", "assistant", "system"):
                continue
            ts = parse_ts(row.get("timestamp"))
            if ts:
                if not started:
                    started = ts
                last_active = ts
            cwd = row.get("cwd") or cwd
            message = row.get("message") if isinstance(row.get("message"), dict) else {}
            content = message.get("content")
            is_sidechain = bool(row.get("isSidechain", False))

            if rtype == "user" and not is_sidechain:
                user_turns += 1
                text = _content_text(content)
                if title is None and text:
                    title = short(text, 120)
                if _has_error(content):
                    last_error = short(_content_text(content)) or "tool error"
            elif rtype == "assistant":
                messages += 1
                usage = message.get("usage")
                if isinstance(usage, dict):
                    tokens.input += int(usage.get("input_tokens", 0) or 0)
                    tokens.output += int(usage.get("output_tokens", 0) or 0)
                    tokens.cache_read += int(usage.get("cache_read_input_tokens", 0) or 0)
                    tokens.cache_write += int(
                        usage.get("cache_creation_input_tokens", 0) or 0
                    )
                if _has_error(content):
                    last_error = short(_content_text(content)) or "tool error"
                for block in content if isinstance(content, list) else []:
                    if (
                        isinstance(block, dict)
                        and block.get("type") == "tool_use"
                        and block.get("name") == "TodoWrite"
                    ):
                        todos = (block.get("input") or {}).get("todos") or []
                        total = len(todos)
                        pending = sum(
                            1 for t in todos
                            if isinstance(t, dict)
                            and t.get("status", "").lower() != "completed"
                        )
            last_row_type = rtype
            last_sidechain = is_sidechain

        if not started:
            return None

        if last_row_type == "user" and not last_sidechain:
            status = "interrupted"
        elif last_error:
            status = "interrupted"
        elif pending:
            status = "active"
        else:
            status = "completed"

        return Session(
            id=sid, source=self.name, cwd=cwd, title=title,
            started_at=started, last_active=last_active,
            message_count=messages, user_messages=user_turns,
            status=status, pending_todos=pending, total_todos=total,
            tokens=tokens, last_error=last_error,
            file_path=str(path),
        )

    def _emit_signals(self, session: Session, snapshot) -> None:
        if session.status == "interrupted":
            snapshot.signals.append(Signal(
                id=stable_id(self.name, "abandoned", session.id),
                source=self.name, kind="abandoned_goal",
                title=f"搁置的目标：{session.title or session.id}",
                detail=session.last_error or "你开过这个头，但会话停在半路，没有继续推进",
                path=session.file_path, cwd=session.cwd,
                last_active=session.last_active,
                factors={"pending_todos": session.pending_todos,
                         "user_turns": session.user_messages},
            ))
        if session.pending_todos:
            snapshot.signals.append(Signal(
                id=stable_id(self.name, "todos", session.id),
                source=self.name, kind="abandoned_goal",
                title=f"未完成的待办：{session.title or session.id}",
                detail=f"{session.pending_todos}/{session.total_todos} 项待办停在原地",
                path=session.file_path, cwd=session.cwd,
                last_active=session.last_active,
                factors={"pending": session.pending_todos,
                         "total": session.total_todos},
            ))
