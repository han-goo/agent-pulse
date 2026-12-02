"""Adapters for the Cline and Roo Code VS Code extensions.

Both extensions can persist task folders under ``~/Documents/<Vendor>/tasks``;
each task folder contains a ``task.md`` transcript (user prompt followed by
tool calls and results) and often ``ui_messages.json``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .base import Adapter, Session, Signal, short, stable_id


class TaskFolderAdapter(Adapter):
    vendor = "Cline"

    def _title_from_task_md(self, task_md: Path) -> str | None:
        try:
            for line in task_md.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines():
                cleaned = line.strip().lstrip("#").strip()
                if cleaned and not cleaned.startswith(
                    ("---", "Act as", "=== SYSTEM", "<environment")
                ):
                    return short(cleaned, 120)
        except OSError:
            return None
        return None

    def _status(self, task_dir: Path) -> tuple[str, str | None]:
        task_md = task_dir / "task.md"
        tail = ""
        if task_md.exists():
            try:
                tail = task_md.read_text(
                    encoding="utf-8", errors="replace"
                )[-2000:].lower()
            except OSError:
                pass
        if "error" in tail or "cancelled" in tail or "interrupted" in tail:
            return "interrupted", "任务末尾出现错误或取消标记"
        if (task_dir / "ui_messages.json").exists():
            return "active", None
        return "unknown", None

    def collect(self, paths: list[Path], snapshot) -> None:
        cutoff = self.config.get("_cutoff_ts")
        tasks_root = paths[0] / "tasks"
        if not tasks_root.is_dir():
            tasks_root = paths[0]
        for task_dir in tasks_root.iterdir():
            if not task_dir.is_dir():
                continue
            task_md = task_dir / "task.md"
            if not task_md.exists():
                continue
            mtime = task_md.stat().st_mtime
            if cutoff and mtime < cutoff:
                continue
            status, note = self._status(task_dir)
            session = Session(
                id=task_dir.name, source=self.name,
                title=self._title_from_task_md(task_md),
                last_active=datetime.fromtimestamp(
                    mtime, tz=timezone.utc
                ).replace(microsecond=0).isoformat(),
                status=status, file_path=str(task_dir),
            )
            if note:
                session.notes.append(note)
            snapshot.sessions.append(session)
            if status == "interrupted":
                snapshot.signals.append(Signal(
                    id=stable_id(self.name, "abandoned", session.id),
                    source=self.name, kind="abandoned_goal",
                    title=f"搁置的目标：{session.title or session.id}",
                    detail=note or "任务开了头但没有完成",
                    path=session.file_path,
                    last_active=session.last_active,
                ))


class ClineAdapter(TaskFolderAdapter):
    name = "cline"
    vendor = "Cline"
    path_candidates = ["home/Documents/Cline"]


class RooCodeAdapter(TaskFolderAdapter):
    name = "roo_code"
    vendor = "Roo Code"
    path_candidates = ["home/Documents/RooCode"]
