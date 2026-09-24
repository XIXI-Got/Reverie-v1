from fastapi import APIRouter

from env_config import get_env
from routers.deps import (
    config,
    logger,
    card_store,
    card_decay,
    ember_embedding,
    subjective_time,
    _ok,
    _err,
    _config_summary,
)

router = APIRouter()


@router.get("/api/health")
async def health():
    """Basic liveness probe."""
    return _ok({"status": "ok"})


@router.get("/api/status")
async def status():
    """System stats + decay state (equivalent to pulse)."""
    try:
        if card_decay:
            await card_decay.ensure_started()
        card_ids = [
            cid for cid in card_store.list_ids()
            if cid and not str(cid).startswith("_")
        ]
        dynamic = len(card_ids)
        data = {
            "version": "1.0.0",
            "buckets": {
                "permanent": 0,
                "dynamic": dynamic,
                "archive": 0,
                "feel": 0,
                "total": dynamic,
                "total_size_kb": 0.0,
            },
            "decay_mode": "natural",
            "embedding_enabled": bool(getattr(ember_embedding, "enabled", False)),
            "buckets_dir": config.get("buckets_dir"),
            "lab_store": bool(config.get("lab_store")),
            "subjective_time": subjective_time.get_state(),
            "using_env_password": bool(get_env("REVERIE_DASHBOARD_PASSWORD")),
            "config_summary": _config_summary(),
        }
        return _ok(data)
    except Exception as e:
        logger.exception("status failed")
        return _err(f"status error: {e}", 500)
