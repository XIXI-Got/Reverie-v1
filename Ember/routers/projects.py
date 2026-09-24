from fastapi import APIRouter, Body

from routers.deps import config, logger, _ok, _err
from project_store import ProjectStore, sanitize_project_id
from file_workspace import FileWorkspace, FileWorkspaceError

router = APIRouter()


def _store() -> ProjectStore:
    return ProjectStore(config)


@router.get("/api/projects")
async def list_projects():
    try:
        return _ok({"projects": _store().list_projects()})
    except Exception as e:
        logger.exception("list_projects failed")
        return _err(f"list projects error: {e}", 500)


@router.post("/api/projects")
async def create_project(payload: dict = Body(default={})):
    try:
        path = str(payload.get("path") or payload.get("root") or "").strip()
        name = str(payload.get("name") or "").strip()
        if not path:
            return _err("path required: specify a directory to create as the project", 422)
        raw_id = str(payload.get("id") or "").strip()
        doc = _store().create(name, path=path, project_id=raw_id)
        return _ok(doc)
    except ValueError as e:
        return _err(str(e), 422)
    except Exception as e:
        logger.exception("create_project failed")
        return _err(f"create project error: {e}", 500)


@router.get("/api/projects/{project_id}")
async def get_project(project_id: str):
    try:
        pid = sanitize_project_id(project_id)
        if not pid:
            return _err("invalid project_id", 422)
        doc = _store().get(pid)
        if not doc:
            return _err("project not found", 404)
        return _ok(doc)
    except Exception as e:
        logger.exception("get_project failed")
        return _err(f"get project error: {e}", 500)


@router.get("/api/projects/{project_id}/changelog")
async def get_project_changelog(
    project_id: str,
    path: str = "",
    limit: int = 200,
):
    """Per-file version timeline from changelog.jsonl (newest first)."""
    try:
        from version_log import normalize_rel_path, read_changelog

        pid = sanitize_project_id(project_id)
        if not pid:
            return _err("invalid project_id", 422)
        if not _store().get(pid):
            return _err("project not found", 404)
        entries = read_changelog(pid, config)
        rel = normalize_rel_path(path)
        if rel:
            entries = [
                e for e in entries
                if normalize_rel_path(str(e.get("path") or "")) == rel
            ]
        # Newest first for UI
        entries = list(reversed(entries))
        lim = max(1, min(int(limit or 200), 2000))
        return _ok({
            "project_id": pid,
            "path": rel or None,
            "entries": entries[:lim],
            "total": len(entries),
        })
    except Exception as e:
        logger.exception("get_project_changelog failed")
        return _err(f"changelog error: {e}", 500)


@router.get("/api/projects/{project_id}/workspace")
async def list_workspace(project_id: str, path: str = "", recursive: bool = False):
    try:
        ws = FileWorkspace(project_id, config)
        listing = ws.list(path, recursive=recursive)
        return _ok({"project_id": ws.project_id, "listing": listing})
    except FileWorkspaceError as e:
        return _err(str(e), 422)
    except Exception as e:
        logger.exception("list_workspace failed")
        return _err(f"list workspace error: {e}", 500)


@router.post("/api/projects/{project_id}/workspace/restore")
async def restore_workspace_file(project_id: str, payload: dict = Body(...)):
    try:
        path = str(payload.get("path") or "").strip()
        if not path:
            return _err("path required", 422)
        snapshot = str(payload.get("snapshot") or "").strip()
        ws = FileWorkspace(project_id, config)
        msg = ws.restore(path, snapshot)
        return _ok({"message": msg, "project_id": ws.project_id})
    except FileWorkspaceError as e:
        return _err(str(e), 422)
    except Exception as e:
        logger.exception("restore_workspace failed")
        return _err(f"restore error: {e}", 500)
