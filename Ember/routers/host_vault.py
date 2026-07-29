import os

from env_config import get_env, resolve_env, canonical_env_name, write_env_var, project_env_path
from fastapi import APIRouter, Body

from routers.deps import _ok, _err

router = APIRouter()


def _project_env_path() -> str:
    return project_env_path()


def _read_env_var(name: str) -> str:
    return resolve_env(canonical_env_name(name), _project_env_path(), "")


def _write_env_var(name: str, value: str) -> None:
    write_env_var(name, value, env_path=_project_env_path())

@router.get("/api/host-vault")
async def host_vault_get():
    """Read REVERIE_HOST_VAULT_DIR from process env or project .env."""
    value = _read_env_var("REVERIE_HOST_VAULT_DIR")
    return _ok({
        "value": value,
        "source": "env" if get_env("REVERIE_HOST_VAULT_DIR") else ("file" if value else ""),
        "env_file": _project_env_path(),
    })

@router.post("/api/host-vault")
async def host_vault_set(payload: dict = Body(...)):
    """Persist REVERIE_HOST_VAULT_DIR to project .env."""
    raw = payload.get("value", "")
    if not isinstance(raw, str):
        return _err("value must be a string", 422)
    value = raw.strip()
    if "\n" in value or "\r" in value or '"' in value or "'" in value:
        return _err("value must not contain quotes or newlines", 422)
    try:
        _write_env_var("REVERIE_HOST_VAULT_DIR", value)
    except Exception as e:
        return _err(f"failed to write .env: {e}", 500)
    return _ok({
        "value": value,
        "env_file": _project_env_path(),
        "note": "已写入 .env；Docker 部署需重启容器使挂载生效。",
    })
