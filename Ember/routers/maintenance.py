from fastapi import APIRouter, Body

from env_config import get_env
from sleep import run_sleep_in_executor, discover_sleep_bridges
from chain_store import ChainStore
from topic_index import TopicIndexStore
from routers.deps import (
    config,
    logger,
    dedup_engine,
    sleep_engine,
    card_store,
    ember_embedding,
    _ok,
    _err,
)

router = APIRouter()


@router.get("/api/integrity")
async def integrity_status():
    """Hash-chain integrity report (auth required via middleware)."""
    try:
        from integrity import verify_all
        report = verify_all()
        return _ok(report.to_dict())
    except Exception as e:
        logger.exception("integrity verify failed")
        return _err(f"integrity error: {e}", 500)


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
async def reset_chains(payload: dict = Body(default={})):
    """Delete all chains, topic index, linked cards, and card embeddings.

    Requires confirm=true (or REVERIE_ALLOW_RESET_CHAINS=1 with confirm).
    """
    try:
        confirm = payload.get("confirm")
        confirmed = confirm is True or str(confirm).strip().lower() in ("1", "true", "yes")
        env_ok = get_env("REVERIE_ALLOW_RESET_CHAINS", "").strip().lower() in (
            "1", "true", "yes",
        )
        # Always require explicit confirm; env alone is not enough.
        if not confirmed:
            return _err(
                "confirm=true required to reset chains "
                "(destructive: chains + topics + cards + embeddings)",
                400,
            )
        if not env_ok and get_env("REVERIE_REQUIRE_RESET_ENV", "").strip().lower() in (
            "1", "true", "yes",
        ):
            return _err("REVERIE_ALLOW_RESET_CHAINS must be set", 403)

        cs = ChainStore(config)
        chain_ids = list(cs.list_ids())

        deleted_cards = 0
        deleted_embeddings = 0
        all_cards = card_store.list_all() if card_store else []
        chain_id_set = set(chain_ids)
        for card in all_cards:
            cid = str(card.get("chain_id") or "").strip()
            if cid and cid in chain_id_set:
                card_id = str(card.get("id") or "").strip()
                if not card_id:
                    continue
                try:
                    if card_store.delete(card_id):
                        deleted_cards += 1
                except Exception as e:
                    logger.warning("reset-chains card delete %s: %s", card_id, e)
                if ember_embedding:
                    try:
                        await ember_embedding.delete(card_id, "card")
                        deleted_embeddings += 1
                    except Exception as e:
                        logger.warning("reset-chains embed delete %s: %s", card_id, e)

        deleted_chains = 0
        for cid in chain_ids:
            if cs.delete(cid):
                deleted_chains += 1

        ts = TopicIndexStore(config)
        topics = ts.list_all()
        deleted_topics = 0
        import os
        for t in topics:
            slug = t.get("slug") or ""
            name = t.get("name") or ""
            path = ts._path(slug or name)
            if os.path.isfile(path):
                os.remove(path)
                deleted_topics += 1

        logger.info(
            "reset-chains: chains=%s topics=%s cards=%s embeddings=%s",
            deleted_chains, deleted_topics, deleted_cards, deleted_embeddings,
        )
        return _ok({
            "deleted_chains": deleted_chains,
            "deleted_topics": deleted_topics,
            "deleted_cards": deleted_cards,
            "deleted_embeddings": deleted_embeddings,
        })
    except Exception as e:
        logger.exception("reset-chains failed")
        return _err(f"reset-chains error: {e}", 500)


@router.post("/api/sleep")
async def sleep(payload: dict = Body(default={})):
    """Background clustering + cross relations (Phase 5). dry_run recommended.
    v3: internally prefers time-aware semantic bridge discovery."""
    if sleep_engine is None:
        return _ok({"message": "Sleep engine not initialized", "dry_run": payload.get("dry_run", True)})

    try:
        dry_run = bool(payload.get("dry_run", True))
        result_text = await run_sleep_in_executor(sleep_engine, dry_run=dry_run)
        return _ok({"result": result_text, "dry_run": dry_run})
    except Exception as e:
        logger.exception("sleep failed")
        return _err(f"sleep error: {e}", 500)


@router.post("/api/sleep/bridges")
async def sleep_bridges(payload: dict = Body(default={})):
    """
    v3 Phase 4: Time-aware semantic bridge discovery.
    Returns SleepBridgeResult with cross-temporal semantic pairs.
    Read-only -- no writes to storage.
    """
    if not ember_embedding or not ember_embedding.enabled:
        return _ok({"bridges": [], "totalBridges": 0, "message": "Embedding engine not enabled"})

    try:
        min_cosine = float(payload.get("min_cosine", 0.55))
        top_k = max(1, min(int(payload.get("top_k", 5)), 20))
        max_bridges = max(1, min(int(payload.get("max_bridges", 20)), 100))

        result = await discover_sleep_bridges(
            card_store, ember_embedding, config,
            min_cosine=min_cosine, top_k=top_k, max_bridges=max_bridges,
        )
        return _ok(result.to_dict())
    except Exception as e:
        logger.exception("sleep/bridges failed")
        return _err(f"sleep/bridges error: {e}", 500)
