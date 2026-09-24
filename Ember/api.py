#!/usr/bin/env python3
# ============================================================
# Module: REST API Wrapper (api.py)
# 模块：REST API 包装层
#
# FastAPI wrapper exposing core Reverie functionality as
# standard JSON REST endpoints for frontend / external callers.
# Uses the exact same engine components as the MCP server.
# 独立于 server.py；复用 BucketManager / IngestEngine 等组件。
#
# Startup (daily):
#   python api.py                 # default API port 1315
#   cd frontend && npm run dev    # UI http://localhost:1314 (proxies /api → :1315)
#   API_PORT=9000 python api.py   # override API port
#   EMBER_SERVE_DIST=1            # opt-in: serve frontend/dist from this process
#
# All responses: { "success": bool, "data": ..., "error": str|null }
# CORS enabled for local frontend development.
# ============================================================

import os
import sys

# ── Parse --config and --port CLI args BEFORE any imports ──
# This must happen before `from routers.deps import config` loads config.ember.yaml
for i, arg in enumerate(sys.argv):
    if arg == "--config" and i + 1 < len(sys.argv):
        os.environ["EMBER_CONFIG"] = sys.argv[i + 1]
    elif arg == "--port" and i + 1 < len(sys.argv):
        os.environ["API_PORT"] = sys.argv[i + 1]

import logging
import asyncio
from contextlib import asynccontextmanager

# Ensure local modules are importable when run as `python api.py`
_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _root)
sys.path.insert(0, os.path.join(_root, "core"))
sys.path.insert(0, os.path.join(_root, "stores"))
sys.path.insert(0, os.path.join(_root, "wander"))
sys.path.insert(0, os.path.join(_root, "routers"))

import uvicorn
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

import dashboard_auth
from routers import (
    auth,
    breath,
    chat,
    context,
    demo,
    experiments,
    health,
    host_vault,
    ingest,
    maintenance,
    memories,
    network,
    lab,
    projects,
    session,
    settings,
    vault,
)
from routers.deps import (
    config,
    logger,
    embedding_engine,
    bucket_mgr,
    dehydrator,
    decay_engine,
    card_decay,
    dedup_engine,
    topic_mixer,
    sleep_engine,
    sleep_scheduler,
    ingest_engine,
    conversation_store,
    memory_service,
    chat_engine,
    subjective_time,
)

# Re-export deps for tests and callers that import api.embedding_engine etc.


@asynccontextmanager
async def lifespan(app: FastAPI):
    import time as _time
    _t0 = _time.time()
    try:
        from snapshot import ensure_repo
        ensure_repo()
    except Exception as e:
        logger.warning("Snapshot ensure_repo skipped: %s", e)
    try:
        from integrity import verify_all
        report = verify_all()
        if report.ok:
            logger.info("Startup integrity verify: ok (%.1fs)", _time.time() - _t0)
        else:
            logger.warning(
                "Startup integrity verify: broken_chain=%s modified=%d missing=%d (%.1fs)",
                report.broken_chain,
                len(report.modified),
                len(report.missing),
                _time.time() - _t0,
            )
    except Exception as e:
        logger.warning("Startup integrity verify skipped: %s", e)

    # Ollama + embedding model (optional; fuzzy surfacing works without it)
    try:
        from ollama_bootstrap import ensure_ollama_ready

        ollama_status = await ensure_ollama_ready(config)
        if ollama_status.get("status") == "ready":
            logger.info("Ollama embedding ready: %s", ollama_status.get("model"))
        elif ollama_status.get("status") == "unavailable":
            logger.warning("Ollama unavailable: %s", ollama_status.get("hint"))
        elif ollama_status.get("status") == "degraded":
            logger.warning("Ollama degraded: %s", ollama_status.get("hint"))
    except Exception as e:
        logger.warning(f"Ollama bootstrap skipped: {e}")

    # Start decay background loop if configured
    try:
        await decay_engine.ensure_started()
    except Exception:
        pass
    try:
        await card_decay.ensure_started()
    except Exception:
        pass
    # One-shot exact/cosine dedup on startup (cleans legacy duplicates without embeddings)
    from bg_tasks import track_background_task

    track_background_task(asyncio.create_task(dedup_engine.run_on_startup_if_configured()))
    try:
        await sleep_scheduler.ensure_started()
    except Exception:
        pass
    try:
        await embedding_engine.ensure_write_worker_started()
    except Exception as e:
        logger.warning(f"Embedding write worker start skipped: {e}")
    # P0-2: periodic backfill scan for pending/failed live-card annotations
    try:
        from live_card_annotate import backfill_scheduler

        await backfill_scheduler.ensure_started()
    except Exception as e:
        logger.warning(f"Live annotate backfill start skipped: {e}")
    yield
    from bg_tasks import cancel_background_tasks

    for name, coro in (
        ("decay_engine", decay_engine.stop()),
        ("card_decay", card_decay.stop()),
        ("sleep_scheduler", sleep_scheduler.stop()),
    ):
        try:
            await coro
        except Exception as e:
            logger.warning("%s shutdown error: %s", name, e)
    try:
        from live_card_annotate import backfill_scheduler

        await backfill_scheduler.stop()
    except Exception as e:
        logger.warning("live annotate backfill shutdown error: %s", e)
    try:
        await cancel_background_tasks()
    except Exception as e:
        logger.warning("background task shutdown error: %s", e)
    try:
        await embedding_engine.stop_write_workers()
    except Exception as e:
        logger.warning(f"Embedding write worker shutdown error: {e}")


app = FastAPI(
    title="Reverie REST API",
    description="REST wrapper over Reverie memory engines (Phase 7+)",
    version="1.0.0",
    lifespan=lifespan,
)

_cors_origins = os.environ.get(
    "REVERIE_CORS_ORIGINS",
    "http://localhost:1314,http://127.0.0.1:1314,http://localhost:1315,"
    "http://127.0.0.1:1315,http://localhost:8000,https://localhost,capacitor://localhost",
).split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _cors_origins if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Paths reachable without auth: health always; config/status only for GET (login page).
_AUTH_EXEMPT_PREFIXES = ("/api/auth/",)
_AUTH_EXEMPT_READ_PATHS = {"/api/config", "/api/status"}
# Test mode: bypass auth for memory test endpoints when no password set
_AUTH_EXEMPT_ALWAYS = {"/api/memories", "/api/memories/purge", "/api/breath", "/api/contextualize", "/api/cards/search"}


@app.middleware("http")
async def dashboard_auth_middleware(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api/"):
        return await call_next(request)
    if path == "/api/health" or path.startswith(_AUTH_EXEMPT_PREFIXES):
        return await call_next(request)
    if path in _AUTH_EXEMPT_ALWAYS:
        return await call_next(request)
    if dashboard_auth.is_setup_needed(config):
        return JSONResponse(
            status_code=403,
            content={
                "success": False,
                "data": None,
                "error": "需先完成初始设置 / Complete initial setup first",
            },
        )
    if request.method == "GET" and path in _AUTH_EXEMPT_READ_PATHS:
        return await call_next(request)
    if dashboard_auth.is_authenticated(request, config):
        return await call_next(request)
    return JSONResponse(
        status_code=401,
        content={"success": False, "data": None, "error": "Unauthorized"},
    )


for _router in (
    auth.router,
    health.router,
    demo.router,
    memories.router,
    breath.router,
    settings.router,
    session.router,
    network.router,
    maintenance.router,
    ingest.router,
    host_vault.router,
    vault.router,
    chat.router,
    context.router,
    experiments.router,
    projects.router,
    lab.router,
):
    app.include_router(_router)

_FRONTEND_DIST = Path(__file__).resolve().parent / "frontend" / "dist"


def _mount_frontend_spa() -> None:
    """Serve built React app with SPA fallback; never intercept /api/* or /auth/*.

    Daily workflow uses Vite on :1314 (HMR) with API on :1315 — dist is NOT mounted
    unless EMBER_SERVE_DIST=1 (release/static smoke). Release port is chosen at ship time.
    """
    if os.environ.get("EMBER_SERVE_DIST", "").strip() not in ("1", "true", "yes", "on"):
        logger.info(
            "frontend dist mount skipped (daily: Vite :1314 → API :1315). "
            "Set EMBER_SERVE_DIST=1 to serve frontend/dist from this process."
        )
        return
    if not _FRONTEND_DIST.is_dir():
        logger.info("frontend/dist not found — static UI disabled (run: cd frontend && npm run build)")
        return

    @app.get("/", include_in_schema=False)
    async def _spa_root():
        return FileResponse(_FRONTEND_DIST / "index.html")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def _spa_fallback(full_path: str):
        if full_path.startswith(("api/", "auth/")):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        candidate = _FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_FRONTEND_DIST / "index.html")

    logger.info("Serving frontend from %s", _FRONTEND_DIST)


_mount_frontend_spa()


if __name__ == "__main__":
    port = int(os.environ.get("API_PORT", "1315"))
    logger.info(f"Starting Ember API on 0.0.0.0:{port}")
    uvicorn.run(
        "api:app",
        host="0.0.0.0",
        port=port,
        reload=False,
        log_level="info",
    )
