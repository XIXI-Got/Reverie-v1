from fastapi import APIRouter, Body

from subjective_time import VALID_MODES
from routers.deps import (
    logger,
    subjective_time,
    _ok,
    _err,
)

router = APIRouter()
@router.get("/api/session")
async def get_session():
    """Phase 8: current subjective tick + interaction mode."""
    return _ok(subjective_time.get_state())

@router.post("/api/session")
async def update_session(payload: dict = Body(...)):
    """Phase 8: set mode and/or advance tick."""
    try:
        if "mode" in payload and payload["mode"] is not None:
            mode = str(payload["mode"]).strip()
            if mode not in VALID_MODES:
                return _err(f"mode must be one of {VALID_MODES}", 422)
            subjective_time.set_mode(mode)
        increment = payload.get("increment", payload.get("tick", 0))
        if isinstance(increment, (int, float)) and int(increment) > 0:
            subjective_time.advance(int(increment))
        return _ok(subjective_time.get_state())
    except ValueError as e:
        return _err(str(e), 422)
    except Exception as e:
        logger.exception("update_session failed")
        return _err(f"session error: {e}", 500)

@router.post("/api/tick")
async def tick(payload: dict = Body(default={})):
    """Phase 8: advance subjective time by n ticks (default 1)."""
    n = 1
    if isinstance(payload, dict):
        raw = payload.get("n", payload.get("increment", 1))
        if isinstance(raw, (int, float)):
            n = max(1, int(raw))
    return _ok(subjective_time.advance(n))
