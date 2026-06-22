from fastapi import APIRouter, Body

from sleep import run_sleep_in_executor
from chain_store import ChainStore
from topic_index import TopicIndexStore
from routers.deps import (
    config,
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

@router.post("/api/maintenance/reset-chains")
async def reset_chains():
    """Delete all chain store + topic index data (for test reset)."""
    try:
        cs = ChainStore(config)
        deleted_chains = len(cs.list_ids())
        for cid in cs.list_ids():
            cs.delete(cid)

        ts = TopicIndexStore(config)
        topics = ts.list_all()
        deleted_topics = len(topics)
        import os
        for t in topics:
            slug = t.get("slug") or ""
            name = t.get("name") or ""
            path = ts._path(slug or name)
            if os.path.isfile(path):
                os.remove(path)

        logger.info(f"reset-chains: deleted {deleted_chains} chains, {deleted_topics} topics")
        return _ok({"deleted_chains": deleted_chains, "deleted_topics": deleted_topics})
    except Exception as e:
        logger.exception("reset-chains failed")
        return _err(f"reset-chains error: {e}", 500)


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
