"""Cross-platform helpers: paths, timestamps, JSONL and read-only SQLite.

Standard library only. Every database is opened in immutable/read-only mode so
the scanner can never modify a product's original data.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def home() -> Path:
    return Path.home()


def data_dirs() -> dict[str, Path]:
    """Standard per-OS data directories keyed by a stable name."""
    h = home()
    system = platform.system()
    if system == "Windows":
        appdata = Path(os.environ.get("APPDATA", str(h / "AppData" / "Roaming")))
        local = Path(os.environ.get("LOCALAPPDATA", str(h / "AppData" / "Local")))
        return {"home": h, "appdata": appdata, "local": local,
                "config": appdata, "share": local}
    if system == "Darwin":
        support = h / "Library" / "Application Support"
        return {"home": h, "appdata": support, "local": support,
                "config": h / ".config", "share": support}
    config = Path(os.environ.get("XDG_CONFIG_HOME", str(h / ".config")))
    share = Path(os.environ.get("XDG_DATA_HOME", str(h / ".local" / "share")))
    return {"home": h, "appdata": config, "local": share,
            "config": config, "share": share}


def expand(value: str | Path) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(value))))


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_ts(value: Any) -> str | None:
    """Normalize epoch seconds/ms or ISO text to a UTC ISO 8601 string."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        epoch = float(value)
        if epoch > 1e12:
            epoch /= 1000.0
        try:
            return datetime.fromtimestamp(epoch, timezone.utc).replace(microsecond=0).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    return None


def iso_to_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    try:
        handle = path.open("r", encoding="utf-8", errors="replace")
    except OSError:
        return
    with handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                yield obj


def open_sqlite_ro(path: Path) -> sqlite3.Connection:
    """Open a SQLite database strictly read-only (works on WAL files too)."""
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def is_sqlite(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def compact(text: Any, limit: int = 160) -> str:
    if text is None:
        return ""
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def stable_id(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


# Dependency, cache and binary directories that never hold agent conversations.
DEFAULT_SKIP_DIRS = frozenset({
    "node_modules", ".git", ".hg", ".svn", "__pycache__",
    "cache", "code cache", "gpucache", "shadercache",
    "dawncache", "dawngraphitecache", "grshacache",
    "service worker", "blob_storage", "indexeddb",
    "local storage", "session storage", "cookies",
    "extensions", "logs", "temp", "tmp", "bin", "obj",
})


def walk_files_bounded(root: Path, suffixes: tuple[str, ...],
                       max_depth: int = 4, max_entries: int = 20000,
                       skip_dirs: frozenset = DEFAULT_SKIP_DIRS
                       ) -> Iterable[Path]:
    """Yield files under ``root`` with bounded depth and entry count.

    Cache/dependency directories are skipped and traversal stops after
    ``max_entries`` entries, so a single huge tree can never hang a scan.
    """
    root = Path(root)
    base_depth = len(root.parts)
    seen_entries = 0
    stack: list[Path] = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            seen_entries += 1
            if seen_entries > max_entries:
                return
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)
            except OSError:
                continue
            child = Path(entry.path)
            if is_file:
                if entry.name.lower().endswith(suffixes):
                    yield child
            elif is_dir:
                if entry.name.lower() in skip_dirs:
                    continue
                depth = len(child.parts) - base_depth
                if depth < max_depth:
                    stack.append(child)
