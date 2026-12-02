"""Config-driven generic adapter for agents without a dedicated parser.

Users declare extra sources in the configuration:

    {"name": "my-agent", "paths": ["~/.my-agent"], "glob": "**/*.jsonl"}

The adapter inventories matching files as sessions with file-level metadata so
the host agent can open and interpret them directly.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .base import Adapter, Session, expand_path, stable_id


class GenericAdapter(Adapter):
    def __init__(self, source_config: dict, config: dict | None = None):
        super().__init__(config)
        self.source_config = source_config
        self.name = source_config.get("name", "generic")
        self.path_candidates = source_config.get("paths", [])
        self.glob_pattern = source_config.get("glob", "**/*")

    def collect(self, paths: list[Path], snapshot) -> None:
        cutoff = self.config.get("_cutoff_ts")
        for root in paths:
            candidates = (
                root.rglob(self.glob_pattern.lstrip("**/"))
                if self.glob_pattern.startswith("**/")
                else root.glob(self.glob_pattern)
            )
            for entry in candidates:
                if not entry.is_file():
                    continue
                mtime = entry.stat().st_mtime
                if cutoff and mtime < cutoff:
                    continue
                last_active = datetime.fromtimestamp(
                    mtime, tz=timezone.utc
                ).replace(microsecond=0).isoformat()
                snapshot.sessions.append(Session(
                    id=stable_id(self.name, str(entry)),
                    source=self.name, title=entry.stem,
                    last_active=last_active, status="unknown",
                    file_path=str(entry),
                ))
