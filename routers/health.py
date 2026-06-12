from fastapi import APIRouter

from env_config import get_env
from routers.deps import (
    config,
    logger,
    bucket_mgr,
    decay_engine,
    embedding_engine,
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
        await decay_engine.ensure_started()
        stats = await bucket_mgr.get_stats()
        permanent = stats.get("permanent_count", 0)
        dynamic = stats.get("dynamic_count", 0)
        archive = stats.get("archive_count", 0)
        feel = stats.get("feel_count", 0)
        data = {
            "version": "1.3.0",
            "buckets": {
                "permanent": permanent,
                "dynamic": dynamic,
                "archive": archive,
                "feel": feel,
                "total": permanent + dynamic + feel,
                "total_size_kb": round(stats.get("total_size_kb", 0), 1),
            },
            "decay_engine": "running" if getattr(decay_engine, "is_running", False) else "stopped",
            "embedding_enabled": bool(getattr(embedding_engine, "enabled", False)),
            "buckets_dir": config.get("buckets_dir"),
            "subjective_time": subjective_time.get_state(),
            "using_env_password": bool(get_env("REVERIE_DASHBOARD_PASSWORD")),
            "config_summary": _config_summary(),
        }
        return _ok(data)
    except Exception as e:
        logger.exception("status failed")
        return _err(f"status error: {e}", 500)
