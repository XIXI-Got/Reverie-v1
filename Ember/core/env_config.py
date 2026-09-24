# ============================================================
# Environment variable helpers — REVERIE_*
# ============================================================

from __future__ import annotations

import os

_REVERIE_ENV_NAMES = (
    "REVERIE_API_KEY",
    "REVERIE_BASE_URL",
    "REVERIE_TRANSPORT",
    "REVERIE_BUCKETS_DIR",
    "REVERIE_PORT",
    "REVERIE_HOOK_URL",
    "REVERIE_HOOK_SKIP",
    "REVERIE_DASHBOARD_PASSWORD",
    "REVERIE_HOST_VAULT_DIR",
    "REVERIE_DEHYDRATION_MODEL",
    "REVERIE_DEHYDRATION_BASE_URL",
    "REVERIE_EMBEDDING_MODEL",
    "REVERIE_EMBEDDING_BASE_URL",
    "REVERIE_EMBEDDING_API_KEY",
    "REVERIE_OLLAMA_API_KEY",
    "REVERIE_CONFIG_PATH",
    "REVERIE_CORS_ORIGINS",
)

# Legacy VESTIGE_* names (read-only fallback when REVERIE_* unset)
_LEGACY_PREFIX = "VESTIGE_"


def _legacy_name(name: str) -> str | None:
    if name.startswith("REVERIE_"):
        return _LEGACY_PREFIX + name[8:]
    return None


def get_env(name: str, default: str = "") -> str:
    """Read env var from os.environ; REVERIE_* falls back to legacy VESTIGE_*."""
    val = os.environ.get(name, "").strip()
    if val:
        return val
    legacy = _legacy_name(name)
    if legacy:
        val = os.environ.get(legacy, "").strip()
        if val:
            return val
    return default


def read_env_from_file(env_path: str, name: str) -> str:
    """Read a single key from .env (with legacy VESTIGE_* fallback)."""
    if not os.path.exists(env_path):
        return ""
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                key = k.strip()
                if key == name or key == _legacy_name(name):
                    return v.strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def resolve_env(name: str, env_file: str | None = None, default: str = "") -> str:
    """Process env first, then optional .env file, then default."""
    val = get_env(name, "")
    if val:
        return val
    if env_file:
        val = read_env_from_file(env_file, name)
        if val:
            return val
    return default


def canonical_env_name(name: str) -> str:
    """Normalize env var name to REVERIE_* when a legacy alias is passed."""
    if name.startswith(_LEGACY_PREFIX):
        return "REVERIE_" + name[len(_LEGACY_PREFIX):]
    return name


def all_known_names() -> tuple[str, ...]:
    return _REVERIE_ENV_NAMES


def resolve_api_key(config: dict | None = None) -> str:
    """LLM API key from config (post load_config) or env."""
    if config:
        key = (config.get("dehydration") or {}).get("api_key", "")
        if str(key).strip():
            return str(key).strip()
    return get_env("REVERIE_API_KEY")


def project_env_path() -> str:
    """Path to project-root .env (parent of core/)."""
    core_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(core_dir)
    return os.path.join(project_root, ".env")


def write_env_var(name: str, value: str, *, env_path: str | None = None) -> None:
    """Upsert a single key in the project .env file (gitignored)."""
    name = canonical_env_name(name)
    env_path = env_path or project_env_path()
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
    os.environ[name] = value
