"""Context budget mark/compact API (#42)."""
from __future__ import annotations

from fastapi import APIRouter, Body, Request

import dashboard_auth
from context_budget import (
    apply_budget_preset,
    list_budget_presets,
    memory_budget_tokens,
    preview_budget_preset,
    read_recent_budget_usage,
    record_context_compact,
    record_context_mark,
    resolve_total_budget_tokens,
)
from routers.deps import (
    config,
    logger,
    card_decay,
    _ok,
    _err,
    _context_budget_settings_snapshot,
    _patch_context_budget_config,
)

router = APIRouter()


def _require_auth(request: Request):
    if not dashboard_auth.is_authenticated(request, config):
        return _err("Unauthorized", 401)
    return None


@router.get("/api/context/budget")
async def get_context_budget(request: Request):
    denied = _require_auth(request)
    if denied:
        return denied
    model = str((config.get("chat") or {}).get("model") or "")
    return _ok({
        "total_budget": resolve_total_budget_tokens(config, model),
        "memory_budget": memory_budget_tokens(config, model),
        "presets": list(list_budget_presets(config).keys()),
    })


@router.post("/api/context/mark")
async def post_context_mark(request: Request, payload: dict = Body(...)):
    denied = _require_auth(request)
    if denied:
        return denied
    try:
        session_id = str(payload.get("session_id") or "").strip()
        if not session_id:
            return _err("session_id required", 422)
        used = int(payload.get("used_tokens") or 0)
        marks = payload.get("marks") if isinstance(payload.get("marks"), list) else []
        model = str(payload.get("model") or (config.get("chat") or {}).get("model") or "")
        result = record_context_mark(
            config,
            session_id=session_id,
            used_tokens=used,
            marks=marks,
            model=model or None,
        )
        return _ok(result)
    except Exception as e:
        logger.exception("context mark failed")
        return _err(str(e), 500)


@router.post("/api/context/compact")
async def post_context_compact(request: Request, payload: dict = Body(...)):
    denied = _require_auth(request)
    if denied:
        return denied
    try:
        session_id = str(payload.get("session_id") or "").strip()
        if not session_id:
            return _err("session_id required", 422)
        refs = payload.get("overflow_refs")
        if not isinstance(refs, list) or not refs:
            return _err("overflow_refs must be a non-empty list", 422)
        action = str(payload.get("action") or "gist").strip().lower()
        model = str(payload.get("model") or (config.get("chat") or {}).get("model") or "")
        result = record_context_compact(
            config,
            session_id=session_id,
            overflow_refs=refs,
            action=action,
            model=model or None,
        )
        return _ok(result)
    except ValueError as e:
        return _err(str(e), 422)
    except Exception as e:
        logger.exception("context compact failed")
        return _err(str(e), 500)


@router.get("/api/context/budget/settings")
async def get_context_budget_settings(request: Request):
    denied = _require_auth(request)
    if denied:
        return denied
    from context_budget import list_budget_presets, read_last_applied_preset

    return _ok({
        **(_context_budget_settings_snapshot()),
        "presets": sorted(list_budget_presets(config).keys()),
        "last_applied_preset": read_last_applied_preset(config),
    })


@router.patch("/api/context/budget/settings")
async def patch_context_budget_settings(request: Request, payload: dict = Body(...)):
    denied = _require_auth(request)
    if denied:
        return denied
    try:
        if not isinstance(payload, dict):
            return _err("body must be a JSON object", 422)
        return _ok(_patch_context_budget_config(payload))
    except Exception as e:
        logger.exception("context budget settings patch failed")
        return _err(str(e), 500)


@router.post("/api/context/preset/{preset_name}")
async def post_context_preset(preset_name: str, request: Request):
    denied = _require_auth(request)
    if denied:
        return denied
    try:
        result = apply_budget_preset(config, preset_name)
        # Presets may carry decay.domain_multipliers → push into the live DecayManager
        # (same instance, background loop untouched) so the next cycle uses them.
        if "decay" in (result.get("applied_keys") or []) and card_decay is not None:
            card_decay.reload_params(config)
            result["decay_reloaded"] = True
            result["domain_multipliers"] = dict(getattr(card_decay, "domain_multipliers", {}) or {})
        return _ok(result)
    except KeyError as e:
        return _err(str(e), 404)
    except ValueError as e:
        return _err(str(e), 422)
    except Exception as e:
        logger.exception("context preset failed")
        return _err(str(e), 500)


@router.get("/api/context/preset/{preset_name}/preview")
async def get_context_preset_preview(preset_name: str, request: Request):
    denied = _require_auth(request)
    if denied:
        return denied
    try:
        return _ok(preview_budget_preset(config, preset_name))
    except KeyError as e:
        return _err(str(e), 404)
    except ValueError as e:
        return _err(str(e), 422)
    except Exception as e:
        logger.exception("context preset preview failed")
        return _err(str(e), 500)


@router.get("/api/context/budget/usage")
async def get_context_budget_usage(request: Request, limit: int = 50):
    denied = _require_auth(request)
    if denied:
        return denied
    try:
        rows = read_recent_budget_usage(config, limit=max(1, min(limit, 200)))
        tokens = [float(r.get("final_tokens") or 0) for r in rows if r.get("final_tokens") is not None]
        shares = [float(r.get("final_share_pct") or 0) for r in rows if r.get("final_share_pct") is not None]
        avg_tokens = round(sum(tokens) / len(tokens), 1) if tokens else 0
        avg_share = round(sum(shares) / len(shares), 1) if shares else 0
        return _ok({
            "recent": rows[-20:],
            "count": len(rows),
            "avg_final_tokens": avg_tokens,
            "avg_share_pct": avg_share,
        })
    except Exception as e:
        logger.exception("context budget usage read failed")
        return _err(str(e), 500)
