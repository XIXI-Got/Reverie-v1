# Project registry under buckets/projects/index.json
# Workspace files live in buckets/projects/{id}/workspace/
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from typing import Any

from utils import load_config, now_iso, normalize_project_id, atomic_json_write

logger = __import__("logging").getLogger("ember.projects")

_write_lock = threading.Lock()

PROJECT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
_UNSAFE_NAME = re.compile(r"[^\w\u4e00-\u9fff\-]+", re.UNICODE)


def sanitize_project_id(project_id: str | None) -> str:
    """Filesystem-safe project id (lowercase, [a-z0-9_-]). Empty if invalid."""
    raw = normalize_project_id(project_id)
    if not raw or not PROJECT_ID_RE.match(raw):
        return ""
    return raw


def slugify_project_name(name: str) -> str:
    s = (name or "").strip().lower()
    s = s.replace(" ", "-")
    s = _UNSAFE_NAME.sub("-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    s = re.sub(r"[^a-z0-9_-]", "", s)
    if not s:
        s = "proj-" + uuid.uuid4().hex[:8]
    if s[0] not in "abcdefghijklmnopqrstuvwxyz0123456789":
        s = "p-" + s
    return s[:63]


def resolve_project_root(path: str, config: dict | None = None) -> str:
    """Validate a user-specified directory, create it, return real absolute path."""
    cfg = config or load_config()
    raw = (path or "").strip().strip('"').strip("'")
    if not raw:
        raise ValueError("请指定要创建的项目目录")
    p = os.path.expanduser(raw)
    if not os.path.isabs(p):
        base = os.path.join(
            os.path.dirname(os.path.abspath(cfg.get("buckets_dir", "buckets"))),
            "workspaces",
        )
        p = os.path.join(base, p)
    p = os.path.abspath(p)
    parent = os.path.dirname(p)
    if not parent or parent == p:
        raise ValueError("不能把磁盘根目录作为项目")
    if os.path.exists(p) and not os.path.isdir(p):
        raise ValueError("该路径已存在且不是目录")
    os.makedirs(p, exist_ok=True)
    real = os.path.realpath(p)
    if not os.path.isdir(real):
        raise ValueError("无法创建项目目录")
    return real


def _projects_root(config: dict | None = None) -> str:
    cfg = config or load_config()
    return os.path.join(cfg.get("buckets_dir", "buckets"), "projects")


def project_dir(project_id: str, config: dict | None = None) -> str:
    pid = sanitize_project_id(project_id)
    if not pid:
        raise ValueError("invalid project_id")
    return os.path.join(_projects_root(config), pid)


def workspace_dir(project_id: str, config: dict | None = None) -> str:
    return os.path.join(project_dir(project_id, config), "workspace")


def snapshots_dir(project_id: str, config: dict | None = None) -> str:
    return os.path.join(project_dir(project_id, config), "snapshots")


def changelog_path(project_id: str, config: dict | None = None) -> str:
    return os.path.join(project_dir(project_id, config), "changelog.jsonl")


class ProjectStore:
    """CRUD for named projects (workspace containers)."""

    def __init__(self, config: dict | None = None):
        self.config = config or load_config()
        self.root = _projects_root(self.config)
        os.makedirs(self.root, exist_ok=True)

    def _index_path(self) -> str:
        return os.path.join(self.root, "index.json")

    def _read_index(self) -> dict:
        path = self._index_path()
        if not os.path.isfile(path):
            return {"projects": []}
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
        except (OSError, json.JSONDecodeError) as e:
            logger.warning("project index load failed: %s", e)
            return {"projects": []}
        projects = data.get("projects")
        if not isinstance(projects, list):
            projects = []
        return {"projects": projects}

    def _write_index(self, data: dict) -> None:
        os.makedirs(self.root, exist_ok=True)
        with _write_lock:
            atomic_json_write(self._index_path(), data)

    def list_projects(self) -> list[dict[str, Any]]:
        items = []
        for p in self._read_index().get("projects") or []:
            if not isinstance(p, dict):
                continue
            pid = sanitize_project_id(p.get("id"))
            if not pid:
                continue
            items.append({
                "id": pid,
                "name": str(p.get("name") or pid),
                "root": str(p.get("root") or workspace_dir(pid, self.config)),
                "created_at": p.get("created_at") or "",
                "updated_at": p.get("updated_at") or "",
            })
        items.sort(key=lambda x: x.get("updated_at") or x.get("created_at") or "", reverse=True)
        return items

    def get(self, project_id: str) -> dict | None:
        pid = sanitize_project_id(project_id)
        if not pid:
            return None
        for p in self.list_projects():
            if p["id"] == pid:
                return p
        return None

    def workspace_root(self, project_id: str) -> str:
        pid = sanitize_project_id(project_id)
        if not pid:
            raise ValueError("invalid project_id")
        for p in self._read_index().get("projects") or []:
            if not isinstance(p, dict):
                continue
            if sanitize_project_id(p.get("id")) != pid:
                continue
            root = str(p.get("root") or "").strip()
            if root:
                return os.path.abspath(root)
            break
        return os.path.abspath(workspace_dir(pid, self.config))

    def ensure_dirs(self, project_id: str) -> str:
        pid = sanitize_project_id(project_id)
        if not pid:
            raise ValueError("invalid project_id")
        ws = self.workspace_root(pid)
        os.makedirs(ws, exist_ok=True)
        os.makedirs(snapshots_dir(pid, self.config), exist_ok=True)
        return ws

    def create(self, name: str = "", *, path: str = "", project_id: str = "") -> dict:
        root = resolve_project_root(path, self.config)
        label = (name or "").strip() or os.path.basename(root.rstrip("\\/")) or "未命名项目"
        pid = sanitize_project_id(project_id) or slugify_project_name(label)
        existing = {p["id"] for p in self.list_projects()}
        if pid in existing:
            pid = f"{pid[:54]}-{uuid.uuid4().hex[:8]}"
        now = now_iso()
        doc = {
            "id": pid,
            "name": label,
            "root": root,
            "created_at": now,
            "updated_at": now,
        }
        data = self._read_index()
        data.setdefault("projects", []).insert(0, doc)
        self._write_index(data)
        os.makedirs(snapshots_dir(pid, self.config), exist_ok=True)
        return doc

    def touch(self, project_id: str) -> None:
        pid = sanitize_project_id(project_id)
        if not pid:
            return
        data = self._read_index()
        now = now_iso()
        for p in data.get("projects") or []:
            if isinstance(p, dict) and sanitize_project_id(p.get("id")) == pid:
                p["updated_at"] = now
                self._write_index(data)
                return
