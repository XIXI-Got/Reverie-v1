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
# Startup:
#   python api.py                 # default port 8080
#   API_PORT=9000 python api.py
#
# All responses: { "success": bool, "data": ..., "error": str|null }
# CORS enabled for local frontend development.
# ============================================================

import os
import sys
import logging
import asyncio
from contextlib import asynccontextmanager

# Ensure local modules are importable when run as `python api.py`
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import dashboard_auth
from routers import (
    breath,
    chat,
    demo,
    health,
    host_vault,
    ingest,
    maintenance,
    memories,
    network,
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
    # One-shot exact/cosine dedup on startup (cleans legacy duplicates without embeddings)
    asyncio.create_task(dedup_engine.run_on_startup_if_configured())
    try:
        await sleep_scheduler.ensure_started()
    except Exception:
        pass
    try:
        await embedding_engine.ensure_write_worker_started()
    except Exception as e:
        logger.warning(f"Embedding write worker start skipped: {e}")
    yield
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
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000",
).split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _cors_origins if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def dashboard_auth_middleware(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api/") or path == "/api/health":
        return await call_next(request)
    if dashboard_auth.is_setup_needed(config):
        return await call_next(request)
    if dashboard_auth.is_authenticated(request, config):
        return await call_next(request)
    return JSONResponse(
        status_code=401,
        content={"success": False, "data": None, "error": "Unauthorized"},
    )


for _router in (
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
):
    app.include_router(_router)


if __name__ == "__main__":
    port = int(os.environ.get("API_PORT", "8080"))
    logger.info(f"Starting Reverie REST API on 0.0.0.0:{port}")
    uvicorn.run(
        "api:app",
        host="0.0.0.0",
        port=port,
        reload=False,
        log_level="info",
    )
