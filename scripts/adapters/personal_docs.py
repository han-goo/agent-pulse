"""Adapter that surfaces personal documents carrying unfinished life business.

Scans the common document folders for resumes, plans, applications,
certificates, goals, notes and papers. Matched files become follow-up signals;
filenames that embed a date are checked for looming or missed deadlines.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from .base import Adapter, Signal, short, stable_id

# Keyword group -> (signal kind, Chinese label)
KEYWORD_GROUPS: list[tuple[tuple[str, ...], str, str]] = [
    (("resume", "cv", "简历"), "life_admin", "简历待更新"),
    (("application", "apply", "申请", "报名"), "life_admin_deadline", "申请/报名事项"),
    (("plan", "roadmap", "计划", "规划"), "abandoned_goal", "搁置的计划文档"),
    (("goal", "目标"), "abandoned_goal", "写下的目标"),
    (("cert", "证书", "资格"), "life_admin", "证书相关事项"),
    (("paper", "thesis", "论文", "作业", "assignment"), "academic_followup", "学业文档待推进"),
    (("note", "笔记"), "personal_note", "笔记材料"),
]

DATE_PATTERN = re.compile(r"(20\d{2})[-_.]?(\d{1,2})[-_.]?(\d{1,2})")
SCAN_DIRS = ("home/Desktop", "home/Documents", "home/Downloads")


class PersonalDocsAdapter(Adapter):
    name = "personal_docs"
    path_candidates = list(SCAN_DIRS)

    def __init__(self, config=None):
        super().__init__(config)
        self.max_files = int(self.config.get("personal_doc_max_files", 200))

    def collect(self, paths: list[Path], snapshot) -> None:
        cutoff = self.config.get("_cutoff_ts")
        seen = 0
        for root in paths:
            if not root.is_dir():
                continue
            for entry in root.rglob("*"):
                if not entry.is_file() or entry.name.startswith("."):
                    continue
                seen += 1
                if seen > self.max_files:
                    break
                if cutoff and entry.stat().st_mtime < cutoff:
                    continue
                self._classify(entry, snapshot)

    def _classify(self, entry: Path, snapshot) -> None:
        name = entry.stem.lower()
        matched = None
        for keywords, kind, label in KEYWORD_GROUPS:
            if any(keyword in name for keyword in keywords):
                matched = (kind, label)
                break
        if matched is None:
            return
        kind, label = matched
        deadline = self._deadline_factor(entry.name)
        if deadline is not None:
            kind = "life_admin_deadline"
        snapshot.signals.append(Signal(
            id=stable_id(self.name, kind, str(entry)),
            source=self.name, kind=kind,
            title=f"{label}：{entry.stem}",
            detail=short(str(entry.parent), 160),
            path=str(entry),
            last_active=_mtime_iso(entry),
            factors={"deadline": deadline},
        ))

    def _deadline_factor(self, filename: str) -> dict | None:
        match = DATE_PATTERN.search(filename)
        if not match:
            return None
        year, month, day = (int(g) for g in match.groups())
        try:
            target = datetime(year, month, day, tzinfo=timezone.utc)
        except ValueError:
            return None
        now = datetime.now(timezone.utc)
        delta_days = (target - now).days
        return {"date": target.date().isoformat(),
                "days_left": delta_days,
                "overdue": delta_days < 0}


def _mtime_iso(path: Path) -> str:
    return datetime.fromtimestamp(
        path.stat().st_mtime, tz=timezone.utc
    ).replace(microsecond=0).isoformat()
