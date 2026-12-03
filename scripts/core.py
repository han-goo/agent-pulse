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
        except (OverflowError, OSErrorError, ValueError):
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
