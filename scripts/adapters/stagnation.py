"""Adapter that detects overall digital inactivity — the core "stagnation" signal.

It looks at the newest modification time across the standard data locations and
reports how many days have passed since any meaningful activity.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .base import Adapter, Signal, stable_id

WATCHED = (
    "home/.claude", "home/.codex", "home/.gemini", "home/.aider",
    "home/.continue", "home/.config/crush", "home/Desktop", "home/Documents",
)


class StagnationAdapter(Adapter):
    name = "stagnation"
    path_candidates = list(WATCHED)

    def __init__(self, config=None):
        super().__init__(config)
        self.threshold_days = float(self.config.get("stagnation_days", 3))

    def scan(self):
        from .base import SourceSnapshot
        snapshot = SourceSnapshot(source=self.name, available=True)
        newest = 0.0
        newest_path = None
        for candidate in self.path_candidates:
            root = self._resolve_candidate(candidate)
            if not root.exists():
                continue
            for entry in root.rglob("*"):
                try:
                    mtime = entry.stat().st_mtime
                except OSError:
                    continue
                if mtime > newest:
                    newest = mtime
                    newest_path = str(entry)
        now = datetime.now(timezone.utc)
        if not newest:
            idle_days = None
            last_active = None
        else:
            last_dt = datetime.fromtimestamp(newest, tz=timezone.utc)
            idle_days = round((now - last_dt).total_seconds() / 86400.0, 1)
            last_active = last_dt.replace(microsecond=0).isoformat()

        if idle_days is None or idle_days >= self.threshold_days:
            snapshot.signals.append(Signal(
                id=stable_id(self.name, "idle"),
                source=self.name, kind="stagnation",
                title=(
                    f"已停滞 {idle_days} 天，没有任何推进性活动"
                    if idle_days is not None
                    else "未检测到任何推进性活动记录"
                ),
                detail=(
                    f"最近活动位置：{newest_path}" if newest_path else "机器上没有目标类活动痕迹"
                ),
                path=newest_path, last_active=last_active,
                factors={"idle_days": idle_days},
            ))
        return snapshot
