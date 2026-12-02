"""Core data models, platform path helpers and the Adapter base class.

Agent Pulse only depends on the Python standard library so the same code runs
on Windows, macOS and Linux without an installation step.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import platform
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


# --------------------------------------------------------------------------- #
# Platform helpers
# --------------------------------------------------------------------------- #
def home() -> Path:
    return Path.home()


def app_data_dirs() -> dict[str, Path]:
    """Return the standard data directories for the current operating system."""
    h = home()
    system = platform.system()
    if system == "Windows":
        appdata = Path(os.environ.get("APPDATA", str(h / "AppData" / "Roaming")))
        local = Path(os.environ.get("LOCALAPPDATA", str(h / "AppData" / "Local")))
        return {"home": h, "appdata": appdata, "localappdata": local,
                "config": appdata, "share": local}
    if system == "Darwin":
        support = h / "Library" / "Application Support"
        return {"home": h, "appdata": support, "localappdata": support,
                "config": h / ".config", "share": support}
    config = Path(os.environ.get("XDG_CONFIG_HOME", str(h / ".config")))
    share = Path(os.environ.get("XDG_DATA_HOME", str(h / ".local" / "share")))
    return {"home": h, "appdata": config, "localappdata": share,
            "config": config, "share": share}


def expand_path(value: str | Path) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(value))))


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_ts(value: Any) -> str | None:
    """Normalize epoch seconds/ms or an ISO string to UTC ISO 8601."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        epoch = float(value)
        if epoch > 1e12:  # milliseconds
            epoch /= 1000.0
        try:
            return datetime.fromtimestamp(epoch, tz=timezone.utc).replace(microsecond=0).isoformat()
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


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #
def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    """Yield dict rows from a JSONL file, skipping malformed lines."""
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


def short(text: Any, limit: int = 160) -> str:
    if text is None:
        return ""
    collapsed = " ".join(str(text).split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 1] + "…"


def stable_id(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def to_jsonable(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj):
        return {k: to_jsonable(v) for k, v in asdict(obj).items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, dict):
        return {k: to_jsonable(v) for k, v in obj.items()}
    return obj


# --------------------------------------------------------------------------- #
# Data models
# --------------------------------------------------------------------------- #
@dataclass
class TokenUsage:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0

    @property
    def total(self) -> int:
        return self.input + self.output + self.cache_read + self.cache_write

    def add(self, other: "TokenUsage") -> None:
        self.input += other.input
        self.output += other.output
        self.cache_read += other.cache_read
        self.cache_write += other.cache_write


@dataclass
class Session:
    id: str
    source: str
    cwd: str | None = None
    title: str | None = None
    started_at: str | None = None
    last_active: str | None = None
    message_count: int = 0
    user_messages: int = 0
    # active | interrupted | completed | abandoned | unknown
    status: str = "unknown"
    pending_todos: int = 0
    total_todos: int = 0
    tokens: TokenUsage = field(default_factory=TokenUsage)
    cost: float | None = None
    last_error: str | None = None
    file_path: str | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class Signal:
    id: str
    source: str
    kind: str
    title: str
    detail: str = ""
    path: str | None = None
    cwd: str | None = None
    last_active: str | None = None
    raw_score: float = 0.0
    factors: dict[str, Any] = field(default_factory=dict)


@dataclass
class SourceSnapshot:
    source: str
    available: bool
    paths: list[str] = field(default_factory=list)
    sessions: list[str] = field(default_factory=list)
    signals: list[Signal] = field(default_factory=list)
    tokens: TokenUsage = field(default_factory=TokenUsage)
    cost: float | None = None
    error: str | None = None


# --------------------------------------------------------------------------- #
# Adapter base class
# --------------------------------------------------------------------------- #
class Adapter:
    """A pluggable source scanner.

    ``path_candidates`` entries are either absolute/expandable strings
    (``~/.claude``, ``%APPDATA%/Cursor``) or ``<dir-key>/<relative>`` tokens
    where the key comes from :func:`app_data_dirs`.
    """

    name: str = "base"
    path_candidates: list[str] = []

    def __init__(self, config: dict[str, Any] | None = None):
        self.config = config or {}
        self.dirs = app_data_dirs()

    def _resolve_candidate(self, candidate: str) -> Path:
        if candidate.startswith(("~", "/", "\\")) or "$" in candidate:
            return expand_path(candidate)
        key, sep, rest = candidate.partition("/")
        base = self.dirs.get(key, self.dirs["home"])
        return base / rest if sep else base

    def resolve_paths(self) -> list[Path]:
        seen: set[str] = set()
        unique: list[Path] = []
        for candidate in self.path_candidates:
            path = self._resolve_candidate(candidate)
            key = str(path)
            if path.exists() and key not in seen:
                seen.add(key)
                unique.append(path)
        return unique

    def is_available(self) -> bool:
        return bool(self.resolve_paths())

    def scan(self) -> SourceSnapshot:
        paths = self.resolve_paths()
        snapshot = SourceSnapshot(
            source=self.name,
            available=bool(paths),
            paths=[str(p) for p in paths],
        )
        if not paths:
            return snapshot
        try:
            self.collect(paths, snapshot)
        except Exception as exc:  # a broken adapter must never abort the scan
            snapshot.error = f"{type(exc).__name__}: {exc}"
        return snapshot

    def collect(self, paths: list[Path], snapshot: SourceSnapshot) -> None:
        raise NotImplementedError
