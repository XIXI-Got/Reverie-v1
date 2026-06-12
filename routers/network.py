from fastapi import APIRouter, Body

from network_graph import build_network_graph, load_chain_network_sources
from routers.deps import (
    config,
    logger,
    bucket_mgr,
    decay_engine,
    embedding_engine,
    topic_mixer,
    _ok,
    _err,
)

router = APIRouter()
@router.get("/api/network")
async def network():
    """Hybrid graph: embedding similarity (sleep-aligned threshold) + relations edges."""
    try:
        await decay_engine.ensure_started()
        all_buckets = await bucket_mgr.list_all(include_archive=False)
        chain_buckets, seq_edges = load_chain_network_sources(config)
        seen = {b["id"] for b in all_buckets}
        for cb in chain_buckets:
            if cb["id"] not in seen:
                all_buckets.append(cb)
                seen.add(cb["id"])
        graph = await build_network_graph(
            all_buckets, embedding_engine, decay_engine, config,
            extra_sequence_edges=seq_edges,
        )
        return _ok(graph)
    except Exception as e:
        logger.exception("network failed")
        return _err(f"network error: {e}", 500)

@router.post("/api/wander")
async def wander(payload: dict = Body(default={})):
    """Vector roam (Phase 4). Returns seed_ids + hits or explanatory message."""
    try:
        if not embedding_engine or not getattr(embedding_engine, "enabled", False):
            return _ok({
                "seed_ids": [],
                "hits": [],
                "message": "向量漫游未启用（embedding.enabled=false 或无有效向量）"
            })

        top_k = max(1, min(int(payload.get("top_k", 5)), 20))
        force_noise = bool(payload.get("force_noise", False))

        res = await topic_mixer.run_wander(top_k=top_k, force_noise=force_noise)
        return _ok(res)
    except Exception as e:
        logger.exception("wander failed")
        return _err(f"wander error: {e}", 500)
