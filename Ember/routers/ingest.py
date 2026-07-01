from fastapi import APIRouter, Query, Body

from routers.deps import (
    logger,
    bucket_mgr,
    embedding_engine,
    ingest_engine,
    _ok,
    _err,
    _embed_bucket_after_create,
)

router = APIRouter()


def _is_pending_review(meta: dict) -> bool:
    tags = meta.get("tags") or []
    return "pending_review" in tags

@router.post("/api/ingest")
async def ingest(payload: dict = Body(...)):
    """External knowledge / news injection (Phase 6, zero LLM)."""
    try:
        content = payload.get("content")
        if not content or not str(content).strip():
            return _err("content is required", 422)

        result = await ingest_engine.ingest(
            content=content,
            source_url=payload.get("source_url"),
            domain=payload.get("domain", "news"),
            custom_scores=payload.get("custom_scores"),
            importance=payload.get("importance", 4),
            valence=payload.get("valence", 0.5),
            arousal=payload.get("arousal", 0.4),
        )
        if isinstance(result, dict) and result.get("status") == "ok" and result.get("bucket_id"):
            await _embed_bucket_after_create(str(result["bucket_id"]), str(content))
        return _ok(result)
    except Exception as e:
        logger.exception("ingest failed")
        return _err(f"ingest error: {e}", 500)

@router.get("/api/ingest/pending")
async def ingest_pending(limit: int = Query(50, ge=1, le=200)):
    """List ingested memories awaiting human review."""
    try:
        all_b = await bucket_mgr.list_all(include_archive=False)
        pending = []
        for b in all_b:
            meta = b.get("metadata", {})
            if not _is_pending_review(meta):
                continue
            body = b.get("content") or ""
            preview = body[:200].replace("\n", " ").strip()
            if len(body) > 200:
                preview += "..."
            pending.append({
                "id": b["id"],
                "name": meta.get("name") or b["id"],
                "content_preview": preview,
                "source": meta.get("source", ""),
                "domain": meta.get("domain", []),
                "created": meta.get("created") or meta.get("last_active"),
            })
        pending.sort(key=lambda x: x.get("created") or "", reverse=True)
        return _ok({"items": pending[:limit], "total": len(pending)})
    except Exception as e:
        logger.exception("ingest_pending failed")
        return _err(f"pending error: {e}", 500)

@router.post("/api/ingest/approve/{bucket_id}")
async def ingest_approve(bucket_id: str):
    """Confirm ingested memory — remove pending_review tag."""
    try:
        bucket = await bucket_mgr.get(bucket_id)
        if not bucket:
            return _err("memory not found", 404)
        meta = bucket.get("metadata", {})
        tags = [t for t in (meta.get("tags") or []) if t != "pending_review"]
        ok = await bucket_mgr.update(bucket_id, tags=tags)
        if not ok:
            return _err("update failed", 500)
        return _ok({"status": "approved", "bucket_id": bucket_id})
    except Exception as e:
        logger.exception("ingest_approve failed")
        return _err(f"approve error: {e}", 500)

@router.post("/api/ingest/reject/{bucket_id}")
async def ingest_reject(bucket_id: str):
    """Reject ingested memory — delete bucket and embedding."""
    try:
        success = await bucket_mgr.delete(bucket_id)
        if success:
            try:
                embedding_engine.delete_embedding(bucket_id)
            except Exception:
                pass
        if not success:
            return _err("memory not found", 404)
        return _ok({"status": "rejected", "bucket_id": bucket_id})
    except Exception as e:
        logger.exception("ingest_reject failed")
        return _err(f"reject error: {e}", 500)
