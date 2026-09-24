# Named LLM endpoints. dehydration remains the active chat snapshot.
from __future__ import annotations

from env_config import get_env, resolve_api_key


def providers(config: dict | None) -> dict:
    raw = (config or {}).get("llm_providers")
    return raw if isinstance(raw, dict) else {}


def find_provider(config: dict | None, model: str) -> tuple[str | None, dict]:
    name = str(model or "").strip()
    if not name:
        return None, {}
    lower = name.lower()
    for pid, spec in providers(config).items():
        if not isinstance(spec, dict):
            continue
        models = spec.get("models") or []
        listed = [str(m).strip() for m in models if str(m).strip()]
        listed_l = [m.lower() for m in listed]
        default = str(spec.get("default_model") or "").strip()
        if name in listed or lower in listed_l or (default and name == default):
            return str(pid), spec
    return None, {}


def public_providers(config: dict | None) -> dict:
    out: dict[str, dict] = {}
    for pid, spec in providers(config).items():
        if not isinstance(spec, dict):
            continue
        out[str(pid)] = {
            "label": spec.get("label") or pid,
            "base_url": spec.get("base_url") or "",
            "models": list(spec.get("models") or []),
        }
    return out


def resolve_chat_api_key(config: dict | None = None) -> str:
    cfg = config or {}
    model = str((cfg.get("dehydration") or {}).get("model") or "").strip()
    _pid, spec = find_provider(cfg, model)
    env_name = str(spec.get("api_key_env") or "").strip()
    if env_name:
        key = get_env(env_name)
        if key:
            return key
        if env_name == "REVERIE_OLLAMA_API_KEY":
            return "ollama"
    return resolve_api_key(cfg)


def bind_chat_model(config: dict, model: str) -> None:
    """Point dehydration (chat snapshot) at the provider that owns this model."""
    name = str(model or "").strip()
    if not name:
        return
    pid, spec = find_provider(config, name)
    dehy = config.setdefault("dehydration", {})
    dehy["model"] = name
    if not spec:
        return
    url = str(spec.get("base_url") or "").strip()
    if url:
        dehy["base_url"] = url
    config.setdefault("llm_roles", {})["chat"] = {
        "provider": pid,
        "model": name,
    }


def apply_active_chat_role(config: dict) -> None:
    role = ((config.get("llm_roles") or {}).get("chat") or {})
    model = str(role.get("model") or "").strip()
    if model:
        bind_chat_model(config, model)
