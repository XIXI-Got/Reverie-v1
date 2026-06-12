from fastapi import APIRouter, Body

from sleep import run_sleep_in_executor
from routers.deps import (
    logger,
    dedup_engine,
    sleep_engine,
    _ok,
    _err,
)

router = APIRouter()
@router.post("/api/dedup")
async def dedup(payload: dict = Body(default={})):
    """Run near-duplicate memory cleanup (cosine threshold from config.dedup)."""
    try:
        dry_run = bool(payload.get("dry_run", False))
        bucket_id = (payload.get("bucket_id") or "").strip()
        if bucket_id:
            result = await dedup_engine.run_local_cycle(bucket_id, dry_run=dry_run)
        else:
            result = await dedup_engine.run_full_cycle(dry_run=dry_run)
        return _ok(result)
    except Exception as e:
        logger.exception("dedup failed")
        return _err(f"dedup error: {e}", 500)

@router.post("/api/sleep")
async def sleep(payload: dict = Body(default={})):
    """Background clustering + cross relations (Phase 5). dry_run recommended."""
    if sleep_engine is None:
        return _ok({"message": "睡眠引擎未初始化", "dry_run": payload.get("dry_run", True)})

    try:
        dry_run = bool(payload.get("dry_run", True))
        result_text = await run_sleep_in_executor(sleep_engine, dry_run=dry_run)
        return _ok({"result": result_text, "dry_run": dry_run})
    except Exception as e:
        logger.exception("sleep failed")
        return _err(f"sleep error: {e}", 500)
