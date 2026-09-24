from fastapi import APIRouter, Body

from routers.deps import (
    config,
    logger,
    _ok,
    _err,
    _config_snapshot,
    _patch_config,
    _patch_embedding_enabled,
    _memory_match_settings_snapshot,
    _patch_memory_match_config,
    _surfacing_settings_snapshot,
    _patch_surfacing_config,
    _chains_settings_snapshot,
    _patch_chains_config,
)

router = APIRouter()

# --- Runtime config (LLM / Embedding) ---
@router.get("/api/config")
async def get_runtime_config():
    """Return current dehydration + embedding config (masked secrets)."""
    return _ok(_config_snapshot())


@router.post("/api/config")
async def update_runtime_config(payload: dict = Body(...)):
    """Update dehydration/embedding/decay config and persist.
    Decay changes hot-reload DecayEngine/DecayManager in place (no chat interrupt).
    """
    try:
        if not isinstance(payload, dict):
            return _err("body must be a JSON object", 422)
        result = _patch_config(payload)
        return _ok(result)
    except Exception as e:
        logger.exception("update_runtime_config failed")
        return _err(f"config error: {e}", 500)


@router.patch("/api/config/embedding-enabled")
async def toggle_embedding_enabled(payload: dict = Body(...)):
    """Toggle embedding enabled state on/off."""
    try:
        enabled = bool(payload.get("enabled", True))
        result = _patch_embedding_enabled(enabled)
        return _ok(result)
    except Exception as e:
        logger.exception("toggle_embedding_enabled failed")
        return _err(f"embedding toggle error: {e}", 500)


@router.get("/api/memory-match/settings")
async def get_memory_match_settings():
    return _ok(_memory_match_settings_snapshot())

@router.patch("/api/memory-match/settings")
async def patch_memory_match_settings(payload: dict = Body(...)):
    try:
        if not isinstance(payload, dict):
            return _err("body must be a JSON object", 422)
        return _ok(_patch_memory_match_config(payload))
    except Exception as e:
        logger.exception("patch_memory_match_settings failed")
        return _err(f"memory-match settings error: {e}", 500)


# --- Dynamic Associations (association_store) ---
import association_store as as_store  # noqa: E402

@router.get("/api/associations")
async def list_associations():
    """List all dynamic keyword associations (merged with static config)."""
    try:
        buckets_dir = config.get("buckets_dir", "buckets")
        data = as_store.merged(buckets_dir, config)
        return _ok(data)
    except Exception as e:
        logger.exception("list_associations failed")
        return _err(f"associations error: {e}", 500)

@router.post("/api/associations")
async def manage_association(payload: dict = Body(...)):
    """
    Add or remove dynamic associations.
    - { action: "add",    keyword: "编程", expansions: ["软件", "代码"] }
    - { action: "remove", keyword: "编程" }
    - { action: "remove_expansion", keyword: "编程", expansion: "软件" }
    """
    try:
        if not isinstance(payload, dict):
            return _err("body must be a JSON object", 422)
        action = str(payload.get("action", "")).strip().lower()
        buckets_dir = config.get("buckets_dir", "buckets")
        keyword = str(payload.get("keyword", "")).strip()
        if not keyword:
            return _err("keyword is required", 422)

        if action == "add":
            expansions = payload.get("expansions")
            if not isinstance(expansions, list):
                return _err("expansions must be a list", 422)
            data = as_store.add(buckets_dir, keyword, [str(e) for e in expansions])
        elif action == "remove":
            data = as_store.remove(buckets_dir, keyword)
        elif action == "remove_expansion":
            expansion = str(payload.get("expansion", "")).strip()
            if not expansion:
                return _err("expansion is required for remove_expansion", 422)
            data = as_store.remove_expansion(buckets_dir, keyword, expansion)
        else:
            return _err("action must be add, remove, or remove_expansion", 422)

        return _ok(data)
    except Exception as e:
        logger.exception("manage_association failed")
        return _err(f"associations error: {e}", 500)

@router.get("/api/surfacing/settings")
async def get_surfacing_settings():
    """Chat auto-surfacing toggle (global default)."""
    return _ok(_surfacing_settings_snapshot())

@router.patch("/api/surfacing/settings")
async def patch_surfacing_settings(payload: dict = Body(...)):
    try:
        if not isinstance(payload, dict):
            return _err("body must be a JSON object", 422)
        return _ok(_patch_surfacing_config(payload))
    except Exception as e:
        logger.exception("patch_surfacing_settings failed")
        return _err(f"surfacing settings error: {e}", 500)

@router.get("/api/chains/settings")
async def get_chains_settings():
    """v2 memory extraction: timeline vs by_topic sort mode."""
    return _ok(_chains_settings_snapshot())

@router.patch("/api/chains/settings")
async def patch_chains_settings(payload: dict = Body(...)):
    """Update chains.extraction_sort and related surfacing options."""
    try:
        if not isinstance(payload, dict):
            return _err("body must be a JSON object", 422)
        snap = _patch_chains_config(payload)
        return _ok(snap)
    except Exception as e:
        logger.exception("patch_chains_settings failed")
        return _err(f"chains settings error: {e}", 500)
