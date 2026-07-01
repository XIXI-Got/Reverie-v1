import os

from env_config import get_env, resolve_env, canonical_env_name
from fastapi import APIRouter, Body

from routers.deps import _ok, _err

router = APIRouter()


def _project_env_path() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")


def _read_env_var(name: str) -> str:
    return resolve_env(canonical_env_name(name), _project_env_path(), "")


def _write_env_var(name: str, value: str) -> None:
    env_path = _project_env_path()
    quoted = f'"{value}"' if value and (" " in value or "#" in value) else value
    new_line = f"{name}={quoted}\n"
    lines: list[str] = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    replaced = False
    for i, raw in enumerate(lines):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, _, _v = stripped.partition("=")
        if k.strip() == name:
            lines[i] = new_line
            replaced = True
            break
    if not replaced:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(new_line)
    with open(env_path, "w", encoding="utf-8") as f:
        f.writelines(lines)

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
