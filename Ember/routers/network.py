from fastapi import APIRouter, Body

import spreading_activation as sa
from network_graph import (
    build_network_graph, build_cognitive_network_graph,
    load_chain_network_sources,
)
from routers.deps import (
    config,
    logger,
    bucket_mgr,
    card_store,
    ember_embedding,
    decay_engine,
    embedding_engine,
    topic_mixer,
    _ok,
    _err,
)

router = APIRouter()


@router.get("/api/network")
async def network():
    """
    Hybrid graph: embedding similarity + relations edges.
    v3: prefers CardStore backend when available, falls back to legacy.
    """
    try:
        # Prefer CardStore graph whenever cards exist (embedding optional).
        # Legacy bucket graph is only used when there are no cards.
        has_cards = False
        try:
            has_cards = bool(card_store and card_store.list_all())
        except Exception:
            has_cards = False
        if has_cards or (ember_embedding and ember_embedding.enabled):
            graph = await build_cognitive_network_graph(
                card_store, ember_embedding, config,
            )
            return _ok(graph)

        # Legacy fallback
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
    """
    Vector roam (Phase 4 / v3).
    Returns WanderResult with seed_ids + hits.
    v3 params: strategy, context_query, multi_hop.
    """
    try:
        if not (
            (ember_embedding and ember_embedding.enabled)
            or (embedding_engine and getattr(embedding_engine, "enabled", False))
        ):
            return _ok({
                "seedIds": [], "seeds": [], "hits": [],
                "strategy": "random", "multiHop": False,
                "message": "Vector roaming not enabled (embedding.enabled=false or no valid vectors)",
            })

        top_k = max(1, min(int(payload.get("top_k", 5)), 20))
        force_noise = bool(payload.get("force_noise", False))
        strategy = str(payload.get("strategy", "random")).strip().lower()
        context_query = (payload.get("context_query") or "").strip() or None
        context_keywords = payload.get("context_keywords") or None
        multi_hop = bool(payload.get("multi_hop", False))
        max_hops = max(1, min(int(payload.get("max_hops", 2)), 4))

        res = await topic_mixer.run_wander(
            top_k=top_k,
            force_noise=force_noise,
            strategy=strategy,
            context_query=context_query,
            context_keywords=context_keywords,
            multi_hop=multi_hop,
            max_hops=max_hops,
        )
        return _ok(res.to_dict())
    except Exception as e:
        logger.exception("wander failed")
        return _err(f"wander error: {e}", 500)


@router.post("/api/spread")
async def spread(payload: dict = Body(default={})):
    """
    Spreading activation (v3).
    Accepts seed_ids and returns ActivationResult.
    """
    try:
        seed_ids = payload.get("seed_ids") or []
        if not seed_ids:
            return _ok({
                "seeds": [], "activated": [], "totalNodes": 0,
                "message": "No seed_ids provided",
            })

        seed_ids = [str(s).strip() for s in seed_ids if s][:20]

        res = await sa.activate(
            seed_ids, config, bucket_mgr, embedding_engine,
            card_store=card_store,
            ember_embedding=ember_embedding,
        )
        return _ok(res.to_dict())
    except Exception as e:
        logger.exception("spread failed")
        return _err(f"spread error: {e}", 500)


@router.post("/api/wander/spread")
async def wander_spread(payload: dict = Body(default={})):
    """
    Unified wander -> spreading activation pipeline (v3 Phase 3.1).
    Returns UnifiedWanderResult with wander + activation + merged.
    """
    try:
        top_k = max(1, min(int(payload.get("top_k", 5)), 20))
        force_noise = bool(payload.get("force_noise", False))
        strategy = str(payload.get("strategy", "random")).strip().lower()

        # Step 1: wander
        wander_res = await topic_mixer.run_wander(
            top_k=top_k, force_noise=force_noise, strategy=strategy,
        )
        if not wander_res.hits:
            from wander_types import UnifiedWanderResult
            return _ok(UnifiedWanderResult(wander_result=wander_res).to_dict())

        # Step 2: use wander hits as seeds for spreading activation
        seed_ids = [h.item_id for h in wander_res.hits[:10]]
        act_res = await sa.activate(
            seed_ids, config, bucket_mgr, embedding_engine,
            card_store=card_store,
            ember_embedding=ember_embedding,
        )

        # Step 3: merge scores
        hits_list = [
            {
                "id": h.item_id, "item_id": h.item_id,
                "item_type": h.item_type, "title": h.title,
                "category": h.category,
                "retrieval_score": h.similarity,
            }
            for h in wander_res.hits
        ]
        merged = sa.merge_scores(hits_list, act_res, config, score_field="retrieval_score")

        from wander_types import UnifiedWanderResult, MergedHit
        merged_hits = [
            MergedHit(
                item_id=m.get("id", m.get("item_id", "")),
                item_type=m.get("item_type", "summary"),
                title=m.get("title", ""),
                category=m.get("category", ""),
                retrieval_score=m.get("retrieval_score", 0),
                activation=m.get("spreading_activation", 0),
                activation_hops=m.get("activation_hops", 0),
                is_seed=m.get("is_seed", False),
                final_score=m.get("final_score", 0),
                source="wander+spread",
            )
            for m in merged
        ]

        return _ok(UnifiedWanderResult(
            wander_result=wander_res,
            activation_result=act_res,
            merged=merged_hits,
        ).to_dict())

    except Exception as e:
        logger.exception("wander/spread failed")
        return _err(f"wander/spread error: {e}", 500)


@router.post("/api/spread/wander")
async def spread_wander(payload: dict = Body(default={})):
    """
    Reverse pipeline: spread activation -> find cold spots -> directed wander.
    Cold spots = structurally central but under-activated nodes.
    Phase 3.2.
    """
    try:
        seed_ids_raw = payload.get("seed_ids") or []
        seed_ids = [str(s).strip() for s in seed_ids_raw if s][:10]
        if not seed_ids:
            return _err("seed_ids required", 400)

        top_k = max(1, min(int(payload.get("top_k", 5)), 20))
        force_noise = bool(payload.get("force_noise", False))

        # Step 1: spreading activation
        act_res = await sa.activate(
            seed_ids, config, bucket_mgr, embedding_engine,
            card_store=card_store,
            ember_embedding=ember_embedding,
        )

        # Step 2: find cold spots (need the multi-edge graph)
        # We need to rebuild the graph to pass to find_cold_spots.
        # In the new path, activate() already built it internally;
        # for this pipeline we save it in a side attribute.
        cold_ids: list[str] = []
        if ember_embedding and ember_embedding.enabled:
            multi_adj = await sa._build_multi_edge_graph(
                card_store, ember_embedding, config,
            )
            cold_ids = sa.find_cold_spots(
                act_res, multi_adj,
                degree_pctile=float(payload.get("cold_degree_pctile", 70)),
                activation_max=float(payload.get("cold_activation_max", 0.3)),
                top_k=min(top_k, len(act_res.activated) if act_res.activated else 5),
            )

        # Step 3: directed wander from cold spots
        wander_hits = []
        if cold_ids and topic_mixer:
            # Use cold spots as context keywords for biased wander
            wander_res = await topic_mixer.run_wander(
                top_k=top_k, force_noise=force_noise,
                strategy="context_biased",
                context_keywords=cold_ids,
            )
            wander_hits = wander_res.hits

        return _ok({
            "activation": act_res.to_dict(),
            "coldSpots": cold_ids,
            "coldSpotCount": len(cold_ids),
            "wanderHits": [h.to_dict() for h in wander_hits],
            "wanderHitCount": len(wander_hits),
        })

    except Exception as e:
        logger.exception("spread/wander failed")
        return _err(f"spread/wander error: {e}", 500)


@router.post("/api/live-slice")
async def force_live_slice(payload: dict = Body(default={})):
    """Manually force-slice live_chain into cards — bypasses boundary detection."""
    try:
        conv_id = str(payload.get("conv_id") or "").strip()
        if not conv_id:
            return _err("conv_id is required", 422)
        from live_chain import chain_id_for_conv
        from live_card_bridge import LiveCardBridge
        from chain_store import ChainStore
        from card_store import CardStore

        chain_id = chain_id_for_conv(conv_id)
        chain_store = ChainStore(config)
        card_store = CardStore(config)
        chain = chain_store.get(chain_id)
        if not chain:
            return _err("no live chain found for this conversation", 404)

        from chain_store import chain_memory_group_id
        from memory_group_store import group_is_immutable

        mg_id = str(payload.get("memory_group_id", chain.get("memory_group_id", "")))
        mg_resolved = mg_id or chain_memory_group_id(chain)
        if mg_resolved and group_is_immutable(mg_resolved):
            logger.info(
                "live-slice skipped conv=%s chain=%s group=%s locked",
                conv_id[:12], chain_id[:12], mg_resolved,
            )
            return _ok({"skipped": True, "reason": "memory group locked"})

        nodes = chain.get("nodes") or []
        if len(nodes) < 2:
            return _err("need at least 2 turns to slice", 422)

        # Direct slice: format all nodes → create one card
        body = chain_store.format_nodes_list(chain_id, nodes, max_chars=4000)
        title = (nodes[0].get("content") or "").strip()
        if "[user]" in title:
            title = title.split("[user]", 1)[-1].strip()[:40]
        category = "personal"  # default for live chat
        import uuid
        cid = "card_" + uuid.uuid4().hex[:12]
        sg = "live:" + conv_id

        card = {
            "id": cid, "title": title, "summary": body, "content": body,
            "category": category, "segment_group": sg,
            "segment_index": 1, "segment_total": 1,
            "node_start": 1, "node_end": len(nodes),
            "chain_id": chain_id, "topic_labels": [],
            "memory_group_id": mg_resolved,
            "timeline_order": 1,
        }
        saved = card_store.save(card)
        if ember_embedding:
            try:
                labels = ", ".join(str(l) for l in (card.get("topic_labels") or []))
                text = f"{title}\n{body}\n{labels}"
                ok = await ember_embedding.generate_and_store(saved, "card", text)
                if not ok:
                    logger.warning("card embedding failed for %s", saved)
            except Exception as e:
                logger.warning("card embedding failed for %s: %s", saved, e)
        logger.info(f"live-slice manual: conv={conv_id[:12]} card={saved} nodes={len(nodes)}")
        return _ok({"card_id": saved, "nodes_sliced": len(nodes)})
    except Exception as e:
        logger.exception("force_live_slice failed")
        return _err(f"live-slice error: {e}", 500)
