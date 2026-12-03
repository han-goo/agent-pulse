"""Source registry: map a discovered reader name to a source class."""
from __future__ import annotations

from typing import Any

from sources.base import SourceBase
from sources.cherrystudio import CherryStudioSource
from sources.claudecode import ClaudeCodeSource
from sources.cline import ClineSource
from sources.codex import CodexSource
from sources.editor import EditorSource
from sources.gemini import GeminiSource
from sources.generic import GenericSource
from sources.workbuddy import WorkBuddySource
from sources.zcode import ZCodeSource

SOURCE_BY_READER: dict[str, type[SourceBase]] = {
    "codex": CodexSource,
    "cherrystudio": CherryStudioSource,
    "workbuddy": WorkBuddySource,
    "zcode": ZCodeSource,
    "claudecode": ClaudeCodeSource,
    "cline": ClineSource,
    "gemini": GeminiSource,
    "editor": EditorSource,
    "generic": GenericSource,
}


def build_source(discovered: Any, config: dict[str, Any] | None = None
                 ) -> SourceBase | None:
    """Return a ready source, or None for encrypted/export-only products."""
    cls = SOURCE_BY_READER.get(discovered.reader)
    if cls is None:
        return None
    return cls(discovered, config)
