from fastapi import APIRouter

from env_config import get_env
from routers.deps import (
    config,
    logger,
    bucket_mgr,
    decay_engine,
    embedding_engine,
    ember_embedding,
    subjective_time,
    _ok,
    _err,
    _config_summary,
)

router = APIRouter()


@router.get("/api/health")
async def health():
    """Liveness probe — process is up (no dependency checks)."""
    return _ok({"status": "ok", "probe": "liveness"})


@router.get("/api/ready")
@router.get("/api/health/ready")
async def readiness():
    """Readiness probe — vault readable; embedding DB openable when enabled."""
    checks: dict = {}
    try:
        buckets_dir = config.get("buckets_dir") or ""
        import os

        checks["buckets_dir_readable"] = bool(buckets_dir) and os.path.isdir(buckets_dir)
        if not checks["buckets_dir_readable"]:
            return _err(
                "readiness failed: buckets_dir missing",
                503,
            )
        # Touch bucket stats (filesystem + index)
        await bucket_mgr.get_stats()
        checks["bucket_stats"] = True
    except Exception as e:
        logger.warning("readiness bucket check failed: %s", e)
        return _err(f"readiness failed: buckets ({e})", 503)

    embed_ok = True
    if getattr(embedding_engine, "enabled", False):
        try:
            db_path = getattr(embedding_engine, "db_path", None)
            if db_path:
                import sqlite3

                conn = sqlite3.connect(db_path)
                try:
                    conn.execute("SELECT 1").fetchone()
                finally:
                    conn.close()
            checks["embedding_db"] = True
        except Exception as e:
            logger.warning("readiness embedding_engine db failed: %s", e)
            embed_ok = False
            checks["embedding_db"] = False
    else:
        checks["embedding_db"] = "skipped"

    if getattr(ember_embedding, "enabled", False):
        try:
            await ember_embedding.count()
            checks["ember_embedding_db"] = True
        except Exception as e:
            logger.warning("readiness ember_embedding db failed: %s", e)
            embed_ok = False
            checks["ember_embedding_db"] = False
    else:
        checks["ember_embedding_db"] = "skipped"

    if not embed_ok:
        return _err("readiness failed: embedding store", 503)

    return _ok({"status": "ready", "probe": "readiness", "checks": checks})


@router.get("/api/status")
async def status():
    """System stats + decay state (auth required; not for anonymous login page)."""
    try:
        await decay_engine.ensure_started()
        stats = await bucket_mgr.get_stats()
        permanent = stats.get("permanent_count", 0)
        dynamic = stats.get("dynamic_count", 0)
        archive = stats.get("archive_count", 0)
        feel = stats.get("feel_count", 0)
        data = {
            "version": "1.0.0",
            "buckets": {
                "permanent": permanent,
                "dynamic": dynamic,
                "archive": archive,
                "feel": feel,
                "total": permanent + dynamic + feel,
                "total_size_kb": round(stats.get("total_size_kb", 0), 1),
            },
            "decay_mode": "natural",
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
