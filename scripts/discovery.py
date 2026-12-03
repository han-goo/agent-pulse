"""Automatic source discovery.

Instead of hard-coding one path per product, the scanner matches a table of
product specs against the real machine and also runs a heuristic sweep of the
home / application-data directories to surface products the table does not
know. Encrypted databases are detected by their file header so they are routed
to the export/import path rather than failing the whole scan.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core import data_dirs, expand, is_sqlite, walk_files_bounded


@dataclass
class ProductSpec:
    name: str
    storage: list[str]                      # candidate storage locations
    client: list[str] = field(default_factory=list)
    format: str = "jsonl"                  # jsonl | sqlite | encrypted | leveldb
    reader: str = ""                       # source module that parses it


@dataclass
class DiscoveredSource:
    name: str
    reader: str
    format: str
    client_found: bool
    storage_paths: list[str] = field(default_factory=list)
    readable: bool = True
    spec_known: bool = True


# Order is also the default display order. Paths use "<dir-key>/<relative>"
# tokens where the key comes from core.data_dirs (home/appdata/local/...).
PRODUCT_SPECS: list[ProductSpec] = [
    ProductSpec("codex", ["home/.codex/sessions"],
                ["home/.codex/config.toml"], "jsonl", "codex"),
    ProductSpec("cherrystudio", ["appdata/CherryStudio/cherrystudio.sqlite"],
                ["appdata/CherryStudio/config.json"], "sqlite", "cherrystudio"),
    ProductSpec("workbuddy",
                ["home/.workbuddy/workbuddy.db", "home/.workbuddy/traces"],
                ["home/.workbuddy/settings.json"], "sqlite", "workbuddy"),
    ProductSpec("zcode", ["home/.zcode/v2/tasks-index.sqlite"],
                ["appdata/ZCode/.updaterId"], "sqlite", "zcode"),
    ProductSpec("trae-cn",
                ["appdata/Trae CN/ModularData/ai-agent/database.db"],
                ["appdata/Trae CN/Preferences"], "encrypted", "encrypted"),
    ProductSpec("doubao-desktop", ["local/Doubao/User Data"],
                ["local/Doubao/Local State"], "encrypted", "encrypted"),
    ProductSpec("claude-code", ["home/.claude/projects"],
                ["home/.claude"], "jsonl", "claudecode"),
    ProductSpec("cline", ["home/.cline"], format="jsonl", reader="cline"),
    ProductSpec("gemini", ["home/.gemini"], format="jsonl", reader="gemini"),
    ProductSpec("vscode", ["appdata/Code/User"],
                ["appdata/Code/User"], "sqlite", "editor"),
    ProductSpec("cursor", ["appdata/Cursor/User"],
                ["appdata/Cursor/User"], "sqlite", "editor"),
    ProductSpec("windsurf", ["appdata/Windsurf/User"],
                ["appdata/Windsurf/User"], "sqlite", "editor"),
]


def _resolve(token: str, dirs: dict[str, Path]) -> Path:
    if token.startswith(("~", "/", "\\")) or "$" in token:
        return expand(token)
    key, sep, rest = token.partition("/")
    base = dirs.get(key, dirs["home"])
    return base / rest if sep else base


def _existing(token: str, dirs: dict[str, Path]) -> Path | None:
    path = _resolve(token, dirs)
    return path if path.exists() else None


def _detect_format(path: Path, declared: str) -> str:
    """Refine the declared format using the actual file header."""
    if path.is_file():
        if is_sqlite(path):
            return "sqlite"
        if declared == "encrypted":
            return "encrypted"
        return declared
    return declared  # directories keep their declared format


def discover(config: dict[str, Any] | None = None) -> list[DiscoveredSource]:
    config = config or {}
    dirs = data_dirs()
    found: list[DiscoveredSource] = []
    seen_paths: set[str] = set()

    for spec in PRODUCT_SPECS:
        if _disabled(config, spec.name):
            continue
        client_found = any(_existing(t, dirs) is not None for t in spec.client)
        storage_paths = []
        for token in spec.storage:
            p = _existing(token, dirs)
            if p is not None and str(p) not in seen_paths:
                seen_paths.add(str(p))
                storage_paths.append(str(p))
        if not storage_paths and not client_found:
            continue
        fmt = spec.format
        if storage_paths:
            fmt = _detect_format(Path(storage_paths[0]), spec.format)
        readable = fmt != "encrypted"
        found.append(DiscoveredSource(
            name=spec.name, reader=spec.reader, format=fmt,
            client_found=client_found, storage_paths=storage_paths,
            readable=readable, spec_known=True,
        ))

    found.extend(_heuristic(dirs, seen_paths, config))
    found.extend(_extras(config, dirs, seen_paths))
    return found


def _disabled(config: dict[str, Any], name: str) -> bool:
    enabled = config.get("sources") or config.get("adapters")
    return isinstance(enabled, dict) and not enabled.get(name, True)


# Real-machine directories that contain JSONL/SQLite but are not AI agent
# products (proxies, sync clients, package containers, reference managers...).
NON_AGENT_DIRS = frozenset({
    ".local", "clash plus", "tencent", "wxdrive", "xqnetwork",
    "zotero", "packages", "quark",
})


def _has_agent_data(root: Path) -> bool:
    """True if a bounded, cache-aware sweep finds agent-style data files."""
    return any(walk_files_bounded(root, (".jsonl", ".sqlite")))


def _heuristic(dirs: dict[str, Path], seen: set[str],
               config: dict[str, Any]) -> list[DiscoveredSource]:
    """Find hidden home dirs / app-data products not covered by the spec table."""
    out: list[DiscoveredSource] = []
    search_roots = [dirs["home"], dirs["appdata"], dirs["local"]]
    for root in search_roots:
        if not root.is_dir():
            continue
        for child in root.iterdir():
            if not child.is_dir() or str(child) in seen:
                continue
            # Skip parents of locations already covered by a product spec so the
            # same data is not re-discovered as a generic source.
            if any(str(s) == str(child)
                   or str(s).startswith(str(child) + os.sep) for s in seen):
                continue
            # Real-machine non-agent apps that happen to hold JSONL/SQLite.
            if child.name.lower() in NON_AGENT_DIRS:
                continue
            has_data = _has_agent_data(child)
            if not has_data:
                continue
            seen.add(str(child))
            out.append(DiscoveredSource(
                name=child.name.lstrip(".").lower() or "unknown",
                reader="generic", format="jsonl", client_found=True,
                storage_paths=[str(child)], readable=True, spec_known=False,
            ))
    return out


def _extras(config: dict[str, Any], dirs: dict[str, Path],
            seen: set[str]) -> list[DiscoveredSource]:
    out: list[DiscoveredSource] = []
    for extra in config.get("extra_sources", []):
        if not isinstance(extra, dict) or not extra.get("name"):
            continue
        paths = []
        for token in extra.get("paths", []):
            p = _existing(token, dirs)
            if p is not None and str(p) not in seen:
                seen.add(str(p))
                paths.append(str(p))
        if paths:
            out.append(DiscoveredSource(
                name=extra["name"], reader="generic",
                format="jsonl", client_found=True, storage_paths=paths,
                readable=True, spec_known=True,
            ))
    return out
