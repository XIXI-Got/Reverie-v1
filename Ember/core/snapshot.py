# ============================================================
# Module: Data directory git snapshots (M1)
# Debounced git commits over buckets_dir memory content.
# ============================================================

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
from typing import Optional

logger = logging.getLogger("ember.snapshot")

_GITIGNORE = """\
# Ember data-dir snapshot: track memory content only
*.db
*.db-wal
*.db-shm
*.json.tmp
.dashboard_sessions.json
.integrity_log.jsonl
.engagement_stats.json
__pycache__/
*.pyc
.git/
"""

_manager: Optional["SnapshotManager"] = None


class SnapshotManager:
    def __init__(self, config: dict):
        snap = config.get("snapshot", {}) or {}
        self.enabled = bool(snap.get("enabled", True))
        self.buckets_dir = os.path.abspath(config.get("buckets_dir", "buckets"))
        self.debounce_seconds = float(snap.get("debounce_seconds", 30))
        remote = (snap.get("remote") or "").strip()
        self.remote = remote or None
        self._pending_reason: str | None = None
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    def ensure_repo(self) -> None:
        if not self.enabled:
            return
        git_dir = os.path.join(self.buckets_dir, ".git")
        os.makedirs(self.buckets_dir, exist_ok=True)
        if not os.path.isdir(git_dir):
            try:
                self._run_git("init")
                ignore_path = os.path.join(self.buckets_dir, ".gitignore")
                if not os.path.isfile(ignore_path):
                    with open(ignore_path, "w", encoding="utf-8") as f:
                        f.write(_GITIGNORE)
                logger.info("Initialized git snapshot repo in %s", self.buckets_dir)
            except Exception as e:
                logger.warning("Snapshot git init failed: %s", e)

    def _run_git(self, *args: str) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env.setdefault("GIT_AUTHOR_NAME", "Ember Snapshot")
        env.setdefault("GIT_AUTHOR_EMAIL", "ember@local")
        env.setdefault("GIT_COMMITTER_NAME", env["GIT_AUTHOR_NAME"])
        env.setdefault("GIT_COMMITTER_EMAIL", env["GIT_AUTHOR_EMAIL"])
        return subprocess.run(
            ["git", "-C", self.buckets_dir, *args],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def _commit_sync(self, reason: str) -> None:
        if not self.enabled:
            return
        self.ensure_repo()
        add = self._run_git("add", "-A")
        if add.returncode != 0:
            logger.warning("Snapshot git add failed: %s", (add.stderr or add.stdout).strip())
            return
        status = self._run_git("status", "--porcelain")
        if status.returncode != 0:
            logger.warning("Snapshot git status failed: %s", (status.stderr or status.stdout).strip())
            return
        if not (status.stdout or "").strip():
            return
        msg = reason.strip() or "ember snapshot"
        commit = self._run_git("commit", "-m", msg)
        if commit.returncode != 0:
            err = (commit.stderr or commit.stdout or "").strip()
            if "nothing to commit" not in err.lower():
                logger.warning("Snapshot git commit failed: %s", err)
            return
        logger.info("Snapshot committed: %s", msg)
        if self.remote:
            push = self._run_git("push", self.remote, "HEAD")
            if push.returncode != 0:
                logger.warning(
                    "Snapshot git push failed: %s",
                    (push.stderr or push.stdout).strip(),
                )

    async def commit_async(self, reason: str) -> None:
        if not self.enabled:
            return
        async with self._lock:
            self._pending_reason = reason.strip() or "ember snapshot"
            if self._task and not self._task.done():
                self._task.cancel()
            try:
                loop = asyncio.get_running_loop()
                self._task = loop.create_task(self._debounced_commit())
            except RuntimeError:
                pass

    async def _debounced_commit(self) -> None:
        try:
            await asyncio.sleep(self.debounce_seconds)
            reason = self._pending_reason or "ember snapshot"
            await asyncio.to_thread(self._commit_sync, reason)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.warning("Snapshot commit_async failed: %s", e)


def init_snapshot(config: dict) -> SnapshotManager:
    global _manager
    _manager = SnapshotManager(config)
    return _manager


def get_snapshot_manager() -> SnapshotManager | None:
    return _manager


def ensure_repo() -> None:
    if _manager:
        _manager.ensure_repo()


async def commit_async(reason: str) -> None:
    if _manager:
        await _manager.commit_async(reason)
