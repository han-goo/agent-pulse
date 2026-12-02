"""Adapter registry for Agent Pulse."""
from __future__ import annotations

from typing import Any

from .base import Adapter
from .stagnation import StagnationAdapter
from .personal_docs import PersonalDocsAdapter
from .claude_code import ClaudeCodeAdapter
from .codex import CodexAdapter
from .gemini import GeminiAdapter
from .editors import CursorAdapter, WindsurfAdapter, VSCodeAdapter
from .cline import ClineAdapter, RooCodeAdapter
from .small_cli import (AiderAdapter, ContinueAdapter, CrushAdapter,
                        OpenCodeAdapter)
from .git_scan import GitAdapter
from .generic import GenericAdapter

# Order doubles as the default display order.
BUILTIN_ADAPTERS: list[type[Adapter]] = [
    StagnationAdapter,
    PersonalDocsAdapter,
    ClaudeCodeAdapter,
    CodexAdapter,
    GeminiAdapter,
    CursorAdapter,
    WindsurfAdapter,
    VSCodeAdapter,
    ClineAdapter,
    RooCodeAdapter,
    AiderAdapter,
    ContinueAdapter,
    CrushAdapter,
    OpenCodeAdapter,
    GitAdapter,
]


def build_adapters(config: dict[str, Any]) -> list[Adapter]:
    enabled = config.get("adapters")
    adapters: list[Adapter] = []
    for cls in BUILTIN_ADAPTERS:
        if isinstance(enabled, dict) and not enabled.get(cls.name, True):
            continue
        adapters.append(cls(config))
    for extra in config.get("extra_sources", []):
        if isinstance(extra, dict) and extra.get("name") and extra.get("paths"):
            adapters.append(GenericAdapter(extra, config))
    return adapters
