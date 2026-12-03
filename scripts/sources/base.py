"""Source base class and shared builders.

A source turns one discovered storage location into unified
:class:`~models.Conversation` objects. Product-specific parsing lives in the
subclasses; every parse is wrapped so a single broken file is reported and
isolated instead of aborting the scan.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from core import stable_id
from models import Message


class SourceBase:
    name = "base"

    def __init__(self, discovered: Any, config: dict[str, Any] | None = None):
        self.d = discovered
        self.config = config or {}
        self.failures: list[str] = []

    def read(self) -> list[Any]:
        conversations: list[Any] = []
        for token in self.d.storage_paths:
            path = Path(token)
            try:
                conversations.extend(self.parse(path))
            except Exception as exc:  # isolate one broken location
                self.failures.append(f"{path}: {type(exc).__name__}: {exc}")
        return conversations

    def parse(self, path: Path) -> list[Any]:
        raise NotImplementedError

    def make_message(self, conversation_id: str, role: str, text: str,
                     seq: int, ts: str | None = None, kind: str = "text",
                     tool_name: str = "", ref: str = "",
                     is_injected: bool = False) -> Message:
        return Message(
            id=stable_id(self.d.name, conversation_id, seq, role, text[:40]),
            source=self.d.name, conversation_id=conversation_id, role=role,
            text=text, ts=ts, seq=seq, kind=kind, tool_name=tool_name,
            ref=ref, is_injected=is_injected,
        )
