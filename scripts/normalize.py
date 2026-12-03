"""Message normalization and noise filtering.

Product sources keep every raw message; this layer decides which messages carry
real user/assistant meaning. Environment blocks, system injections and
sub-agent inherited context are excluded from the user's own activity, exact
duplicates are collapsed, while tool events stay available for the
"what you tried" analysis. Nothing is deleted from the original conversation.
"""
from __future__ import annotations

from typing import Any

from models import (KIND_ENV, ROLE_SUBAGENT, ROLE_SYSTEM, ROLE_TOOL,
                    ROLE_USER, Conversation, Message)


def _is_noise(message: Message) -> bool:
    if message.is_injected or message.kind == KIND_ENV:
        return True
    if message.role in (ROLE_SYSTEM, ROLE_SUBAGENT):
        return True
    return not message.text.strip()


def _dedup(messages: list[Message]) -> list[Message]:
    seen: set[str] = set()
    out: list[Message] = []
    for message in messages:
        key = f"{message.role}|{' '.join(message.text.split())}"
        if key in seen:
            continue
        seen.add(key)
        out.append(message)
    return out


def effective_messages(conv: Conversation) -> list[Message]:
    """Meaningful user/assistant messages, de-duplicated and ordered."""
    kept = [m for m in conv.messages if not _is_noise(m)]
    return _dedup(sorted(kept, key=lambda m: m.seq))


def tool_events(conv: Conversation) -> list[Message]:
    return sorted(
        [m for m in conv.messages if m.role == ROLE_TOOL and m.text.strip()],
        key=lambda m: m.seq)


def user_messages(conv: Conversation) -> list[Message]:
    return [m for m in effective_messages(conv) if m.role == ROLE_USER]


def normalize_all(conversations: list[Conversation]) -> list[Conversation]:
    """Attach counts and a clean-title flag for downstream stages."""
    for conv in conversations:
        effective = effective_messages(conv)
        conv.notes = list(conv.notes)
        conv.notes.append(
            f"有效消息 {len(effective)} 条（原始 {len(conv.messages)} 条）")
        if not conv.title:
            first_user = next(
                (m for m in effective if m.role == ROLE_USER), None)
            if first_user:
                conv.title = first_user.text
    return conversations
