"""Adapter that inspects Git repositories for work that needs follow-up.

Repository candidates come from configured project roots and the working
directories observed in agent sessions. All git commands run non-interactively
with a short timeout; failures degrade to per-repository notes rather than
aborting the scan.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .base import Adapter, Signal, short, stable_id


class GitAdapter(Adapter):
    name = "git"
    path_candidates: list[str] = []  # repositories are discovered dynamically

    def _run_git(self, repo: Path, *args: str) -> tuple[int, str]:
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GCM_INTERACTIVE"] = "never"
        try:
            proc = subprocess.run(
                ["git", "-C", str(repo), *args],
                capture_output=True, text=True, timeout=15, env=env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 1, str(exc)
        return proc.returncode, (proc.stdout or proc.stderr)

    def _discover_repos(self) -> list[Path]:
        found: dict[str, Path] = {}
        roots = [Path(p) for p in self.config.get("roots", [])]
        max_depth = int(self.config.get("max_depth", 3))
        for root in roots:
            if not root.is_dir():
                continue
            if (root / ".git").exists():
                found[str(root)] = root
                continue
            depth = 0
            frontier = [root]
            while frontier and depth < max_depth:
                next_frontier = []
                for directory in frontier:
                    try:
                        children = [c for c in directory.iterdir() if c.is_dir()]
                    except OSError:
                        continue
                    for child in children:
                        if (child / ".git").exists():
                            found[str(child)] = child
                        elif not child.name.startswith("."):
                            next_frontier.append(child)
                frontier = next_frontier
                depth += 1
        for cwd in self.config.get("cwd_hints", []):
            repo = Path(cwd)
            if repo.is_dir() and (repo / ".git").exists():
                found[str(repo)] = repo
        return list(found.values())

    def scan(self):
        from .base import SourceSnapshot
        snapshot = SourceSnapshot(source=self.name, available=True)
        for repo in self._discover_repos():
            self._inspect_repo(repo, snapshot)
        return snapshot

    def _inspect_repo(self, repo: Path, snapshot) -> None:
        code, output = self._run_git(repo, "status", "--porcelain")
        if code != 0:
            snapshot.error = short(output)
            return
        changed = [line for line in output.splitlines() if line.strip()]
        if changed:
            snapshot.signals.append(Signal(
                id=stable_id(self.name, "dirty", repo),
                source=self.name, kind="idle_project",
                title=f"搁置的项目有未收尾改动：{repo.name}（{len(changed)} 个文件）",
                detail=short("; ".join(changed), 240),
                path=str(repo), cwd=str(repo),
                factors={"changed_files": len(changed)},
            ))

        upstream_code, _ = self._run_git(repo, "rev-parse", "@{u}")
        if upstream_code == 0:
            code, output = self._run_git(
                repo, "log", "--oneline", "@{u}..HEAD"
            )
        else:
            # No upstream configured: commits exist only on this machine.
            code, output = self._run_git(repo, "log", "--oneline", "-n", "10")
        if code == 0:
            commits = [line for line in output.splitlines() if line.strip()]
            if commits:
                no_upstream = upstream_code != 0
                snapshot.signals.append(Signal(
                    id=stable_id(self.name, "unpushed", repo),
                    source=self.name, kind="idle_project",
                    title=(
                        f"项目成果只存在本机、没有对外推进：{repo.name}"
                        if no_upstream
                        else f"搁置的提交未推送：{repo.name}"
                    ),
                    detail=short("; ".join(commits), 240),
                    path=str(repo), cwd=str(repo),
                    factors={"commits": len(commits),
                             "no_upstream": no_upstream},
                ))

        code, output = self._run_git(repo, "stash", "list")
        if code == 0 and output.strip():
            snapshot.signals.append(Signal(
                id=stable_id(self.name, "stash", repo),
                source=self.name, kind="idle_project",
                title=f"项目里压着 {len(output.splitlines())} 条未处理的 stash：{repo.name}",
                detail=short(output, 200),
                path=str(repo), cwd=str(repo),
            ))
