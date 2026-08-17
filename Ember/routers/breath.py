from fastapi import APIRouter, Query, Body

import asyncio

from card_surfacing import _card_search_hit, CardSurfacing
from routers.memories import _project_meta_fields
from utils import normalize_project_id
from routers.deps import (
    config,
    logger,
    bucket_mgr,
    decay_engine,
    embedding_engine,
    subjective_time,
    query_expander,
    llm_reranker,
    ember_store,
    ember_embedding,
    _ok,
    _err,
)

router = APIRouter()
@router.post("/api/breath")
async def breath(payload: dict = Body(...)):
    """
    Retrieval / surfacing.
    Supports hybrid search (Phase 7) when query present.
    Returns structured hits (not Claude text blob) for frontend use.
    """
    try:
        await decay_engine.ensure_started()
        subjective_time.advance(1)

        query = (payload.get("query") or "").strip()
        project_id = normalize_project_id(payload.get("project_id"))
        domain = payload.get("domain")
        if isinstance(domain, str):
            domain = [d.strip() for d in domain.split(",") if d.strip()] or None
        use_context = bool(payload.get("use_context", True))
        top_k = max(1, min(int(payload.get("top_k", 20)), 50))

        # ── 用户画像：user_id → profile_name 注入（供「我→名字」归一化）──
        # profile_name 塞进 config.memory_match，供检索切词与卡片标注共用。
        user_id = str(payload.get("user_id") or "").strip()
        if user_id:
            try:
                imp = await ember_store.impressions.get_impression(user_id)
                profile_name = str(getattr(imp, "name", None) or "").strip() if imp else ""
                config.setdefault("memory_match", {})["profile_name"] = profile_name
            except Exception as e:
                logger.debug(f"profile_name resolve failed for {user_id!r}: {e}")
                config.setdefault("memory_match", {})["profile_name"] = ""

        retrieval_cfg = config.get("retrieval", {}) or {}
        bm25_w = float(retrieval_cfg.get("bm25_weight", 0.3))
        rec_g = float(retrieval_cfg.get("recency_gamma", 0.1))

        # Note: full conversation buffer context is MCP-server private.
        # For standalone REST we accept the flag but operate on raw query.
        # (Frontend can manage its own recent-turn context if desired.)

        if not query:
            if project_id:
                entries = bucket_mgr._collect_list_entries_by_project(
                    project_id, include_archive=False
                )
                scored = sorted(
                    entries,
                    key=lambda b: decay_engine.calculate_score(b.get("metadata", {})),
                    reverse=True,
                )[:top_k]
                hits = []
                for b in scored:
                    m = b.get("metadata", {})
                    hits.append({
                        "id": b["id"],
                        "name": m.get("name"),
                        "domain": m.get("domain", []),
                        "score": round(decay_engine.calculate_score(m), 4),
                        "valence": m.get("valence"),
                        "arousal": m.get("arousal"),
                        "last_active": m.get("last_active"),
                        "type": m.get("type"),
                        **_project_meta_fields(m),
                    })
                return _ok({"mode": "project_replay", "project_id": project_id, "hits": hits})

            # surfacing mode (weight pool)
            all_b = await bucket_mgr.list_all(include_archive=False)
            unresolved = [
                b for b in all_b
                if not b.get("metadata", {}).get("resolved")
                and b.get("metadata", {}).get("type") not in ("permanent", "feel")
                and not b.get("metadata", {}).get("pinned")
                and not b.get("metadata", {}).get("protected")
            ]
            scored = sorted(
                unresolved,
                key=lambda b: decay_engine.calculate_score(b.get("metadata", {})),
                reverse=True,
            )[:top_k]
            hits = []
            for b in scored:
                m = b.get("metadata", {})
                hits.append({
                    "id": b["id"],
                    "name": m.get("name"),
                    "domain": m.get("domain", []),
                    "score": round(decay_engine.calculate_score(m), 4),
                    "valence": m.get("valence"),
                    "arousal": m.get("arousal"),
                    "last_active": m.get("last_active"),
                    "type": m.get("type"),
                    **_project_meta_fields(m),
                })
            return _ok({"mode": "surfacing", "hits": hits})

        # search mode: active fuzzy query
        # v3: prefer ember_store when available, fall back to legacy memory_query
        match_mode = payload.get("match_mode")
        use_active = payload.get("use_active_query", True)
        use_cognitive = (
            payload.get("use_cognitive", False)
            and ember_store is not None
        )
        if use_active:
            # ── Query expansion ──
            expanded_queries: list[str] = []
            if query_expander.enabled:
                try:
                    expanded_queries = await query_expander.expand(query)
                    if expanded_queries:
                        logger.info(f"Query expanded: {query!r} → {expanded_queries}")
                except Exception as e:
                    logger.warning(f"Query expansion failed (silent): {e}")

            # ── v3: events + CardStore cognitive search ──
            if use_cognitive:
                raw_hits = await _breath_cognitive(
                    ember_store, config, ember_embedding, query, expanded_queries, top_k,
                )
            else:
                # ── legacy: active_memory_query on old buckets ──
                from memory_query import active_memory_query

                raw_hits = await active_memory_query(
                    query,
                    config,
                    bucket_mgr,
                    embedding_engine,
                    limit=top_k,
                    match_mode=match_mode,
                    project_id=project_id,
                )

                # Merge expanded queries
                if expanded_queries:
                    by_id: dict[str, dict] = {h["id"]: h for h in raw_hits}
                    for eq in expanded_queries:
                        try:
                            eq_hits = await active_memory_query(
                                eq, config, bucket_mgr, embedding_engine,
                                limit=top_k, match_mode=match_mode,
                                project_id=project_id,
                            )
                            for h in eq_hits:
                                bid = h.get("id", "")
                                if bid in by_id:
                                    if float(h.get("score", 0)) > float(by_id[bid].get("score", 0)):
                                        by_id[bid] = h
                                else:
                                    by_id[bid] = h
                        except Exception as e:
                            logger.warning(f"Expanded query search failed for {eq!r}: {e}")
                    raw_hits = sorted(by_id.values(), key=lambda h: float(h.get("score", 0) or 0), reverse=True)

            # ── LLM rerank ──
            if llm_reranker.enabled and raw_hits and query.strip():
                try:
                    candidates = []
                    for h in raw_hits:
                        candidates.append({
                            "id": h.get("id", ""),
                            "title": (h.get("title") or "")[:40],
                            "summary": (h.get("summary") or "")[:120],
                        })
                    reranked = await llm_reranker.rerank(query, raw_hits)
                    if reranked:
                        raw_hits = reranked
                        logger.info(f"LLM rerank applied: {len(raw_hits)} items for {query!r}")
                except Exception as e:
                    logger.warning(f"LLM rerank failed (silent): {e}")

            hits = []
            for h in raw_hits:
                hits.append({
                    "id": h["id"],
                    "name": h.get("title"),
                    "title": h.get("title"),
                    "timestamp": h.get("timestamp"),
                    "chain_id": h.get("chain_id"),
                    "node_index": h.get("node_index"),
                    "summary": h.get("summary"),
                    "content_preview": h.get("summary"),
                    "content": h.get("summary"),
                    "retrieval_score": h.get("score"),
                    "score": h.get("score"),
                    "match_mode": h.get("match_mode"),
                    "source": h.get("source"),
                    "topics": h.get("topics"),
                    "project_id": h.get("project_id") or "",
                })
            return _ok({
                "mode": "query",
                "query": query,
                "match_mode": raw_hits[0].get("match_mode") if raw_hits else match_mode,
                "hits": hits,
            })

        surf = config.get("surfacing", {}) or {}
        min_score = float(surf.get("min_retrieval_score") or surf.get("min_cosine", 0.8))
        req_cfg = dict(config)
        if payload.get("extraction_sort") in ("narrative", "timeline", "by_topic"):
            req_cfg["chains"] = {**(config.get("chains") or {}), "extraction_sort": payload["extraction_sort"]}
        matches = await bucket_mgr.search_for_surfacing(
            query,
            limit=top_k,
            domain_filter=domain,
            config=req_cfg,
            project_id=project_id,
        )
        matches = [
            m for m in matches
            if float(m.get("retrieval_score") or 0.0) >= min_score
        ][:top_k]
        hits = []
        for m in matches:
            meta = m.get("metadata", {})
            body = m.get("content", "") or ""
            preview = body[:120].replace("\n", " ").strip()
            if len(body) > 120:
                preview += "..."
            hits.append({
                "id": m["id"],
                "name": meta.get("name"),
                "domain": meta.get("domain", []),
                "retrieval_score": m.get("retrieval_score"),
                "cosine_score": m.get("cosine_score"),
                "score": m.get("score"),
                "valence": meta.get("valence"),
                "arousal": meta.get("arousal"),
                "last_active": meta.get("last_active"),
                "vector_match": m.get("vector_match", False),
                "type": meta.get("type"),
                "content_preview": preview,
                "content": body,
                **_project_meta_fields(meta),
            })
        return _ok({"mode": "search", "query": query, "hits": hits})
    except Exception as e:
        logger.exception("breath failed")
        return _err(f"breath error: {e}", 500)

@router.get("/api/query")
async def query_memories_get(
    keyword: str = Query(..., min_length=1),
    limit: int = Query(30, ge=1, le=100),
    match_mode: str | None = Query(None),
    project_id: str | None = Query(None, description="Filter to project (normalized lowercase)"),
):
    """Active memory scan: titles + chain nodes + summaries (user-initiated only)."""
    try:
        from memory_query import active_memory_query

        hits = await active_memory_query(
            keyword,
            config,
            bucket_mgr,
            embedding_engine,
            limit=limit,
            match_mode=match_mode,
            project_id=normalize_project_id(project_id),
        )
        return _ok({
            "keyword": keyword.strip(),
            "match_mode": hits[0].get("match_mode") if hits else (match_mode or "fuzzy"),
            "count": len(hits),
            "hits": hits,
        })
    except Exception as e:
        logger.exception("query_memories failed")
        return _err(f"query error: {e}", 500)

@router.post("/api/query")
async def query_memories_post(payload: dict = Body(...)):
    """POST variant for /query with body { keyword, limit?, match_mode? }."""
    try:
        from memory_query import active_memory_query

        keyword = (payload.get("keyword") or payload.get("query") or "").strip()
        if not keyword:
            return _err("keyword is required", 422)
        limit = max(1, min(int(payload.get("limit", 30)), 100))
        hits = await active_memory_query(
            keyword,
            config,
            bucket_mgr,
            embedding_engine,
            limit=limit,
            match_mode=payload.get("match_mode"),
            project_id=normalize_project_id(payload.get("project_id")),
        )
        return _ok({
            "keyword": keyword,
            "match_mode": hits[0].get("match_mode") if hits else payload.get("match_mode"),
            "count": len(hits),
            "hits": hits,
        })
    except Exception as e:
        logger.exception("query_memories post failed")
        return _err(f"query error: {e}", 500)

@router.get("/api/breath-debug")
async def breath_debug(
    q: str = Query("", description="Search query"),
    valence: float | None = Query(None),
    arousal: float | None = Query(None),
):
    """Per-bucket scoring breakdown for the test console."""
    try:
        await decay_engine.ensure_started()
        all_buckets = await bucket_mgr.list_all(include_archive=False)
        results = []
        w = {
            "topic": bucket_mgr.w_topic,
            "emotion": bucket_mgr.w_emotion,
            "time": bucket_mgr.w_time,
            "importance": bucket_mgr.w_importance,
        }
        w_sum = sum(w.values())

        for bucket in all_buckets:
            meta = bucket.get("metadata", {})
            bid = bucket["id"]
            try:
                topic = bucket_mgr._calc_topic_score(q, bucket) if q else 0.0
                emotion = bucket_mgr._calc_emotion_score(valence, arousal, meta)
                time_s = bucket_mgr._calc_time_score(meta)
                imp = max(1, min(10, int(meta.get("importance", 5)))) / 10.0
                raw_total = (
                    topic * w["topic"]
                    + emotion * w["emotion"]
                    + time_s * w["time"]
                    + imp * w["importance"]
                )
                normalized = (raw_total / w_sum) * 100 if w_sum > 0 else 0
                resolved = meta.get("resolved", False)
                if resolved:
                    normalized *= 0.3
                results.append({
                    "id": bid,
                    "name": meta.get("name", bid),
                    "domain": meta.get("domain", []),
                    "type": meta.get("type", "dynamic"),
                    "resolved": resolved,
                    "pinned": meta.get("pinned", False),
                    "scores": {
                        "topic": round(topic, 4),
                        "emotion": round(emotion, 4),
                        "time": round(time_s, 4),
                        "importance": round(imp, 4),
                    },
                    "weights": w,
                    "raw_total": round(raw_total, 4),
                    "normalized": round(normalized, 2),
                    "passed_threshold": normalized >= bucket_mgr.fuzzy_threshold,
                })
            except Exception:
                continue

        results.sort(key=lambda x: x["normalized"], reverse=True)
        passed = [r for r in results if r["passed_threshold"]]
        return _ok({
            "query": q,
            "valence": valence,
            "arousal": arousal,
            "weights": w,
            "threshold": bucket_mgr.fuzzy_threshold,
            "total_candidates": len(results),
            "passed_count": len(passed),
            "results": results[:50],
        })
    except Exception as e:
        logger.exception("breath_debug failed")
        return _err(f"breath-debug error: {e}", 500)


# ============================================================
# Helper: events + CardStore search with QE merge
# ============================================================
async def _search_cards_offloop(
    query: str,
    config: dict,
    *,
    ember_embedding=None,
    limit: int = 20,
) -> list[dict]:
    """CardStore text match + optional embedding merge, sync IO off the event loop."""
    q = (query or "").strip()
    if not q:
        return []

    def _text_pass() -> tuple[CardSurfacing, dict[str, dict]]:
        surfacing = CardSurfacing(config)
        by_id: dict[str, dict] = {}
        for text_score, card in surfacing.matching_cards(q, limit=limit):
            cid = str(card.get("id") or "")
            if not cid:
                continue
            norm_score = min(1.0, float(text_score) / 100.0)
            by_id[cid] = _card_search_hit(card, norm_score, "text")
        return surfacing, by_id

    surfacing, by_id = await asyncio.to_thread(_text_pass)

    if ember_embedding and ember_embedding.enabled:
        try:
            vec_hits = await ember_embedding.search_by_text(
                q, top_k=limit, item_type="card",
            )
            for item_id, _itype, sim in vec_hits:
                cid = str(item_id)
                if cid in by_id:
                    if float(sim) > float(by_id[cid]["score"]):
                        by_id[cid]["score"] = float(sim)
                        by_id[cid]["source"] = "embedding"
                    continue
                card = await asyncio.to_thread(surfacing.cards.get, cid)
                if not card:
                    continue
                by_id[cid] = _card_search_hit(card, float(sim), "embedding")
        except Exception as e:
            logger.warning(f"Card embedding search failed: {e}")

    hits = sorted(by_id.values(), key=lambda h: float(h.get("score") or 0), reverse=True)
    return hits[:limit]


async def _breath_cognitive(
    ember_store,
    config: dict,
    ember_embedding,
    query: str,
    expanded_queries: list[str],
    top_k: int,
) -> list[dict]:
    """Search events + CardStore cards, merge with expanded queries."""
    all_queries = [query] + (expanded_queries or [])
    by_id: dict[str, dict] = {}

    for q in all_queries:
        if not q.strip():
            continue
        try:
            event_results = await ember_store.search_events(
                user_id="",
                query=q,
                limit=top_k * 2,
            )
            card_hits = await _search_cards_offloop(
                q,
                config,
                ember_embedding=ember_embedding,
                limit=top_k * 2,
            )
        except Exception as e:
            logger.warning(f"Cognitive search failed for {q!r}: {e}")
            continue

        for sr in event_results:
            entry = sr.entry
            eid = getattr(entry, "id", "") or ""
            if not eid:
                continue
            if eid in by_id and float(sr.score) <= float(by_id[eid].get("score", 0)):
                continue
            message = getattr(entry, "message", "") or ""
            reply = getattr(entry, "reply", "") or ""
            summary = message
            if reply:
                summary = f"{message}\n{reply}" if message else reply
            by_id[eid] = {
                "id": eid,
                "title": message[:80] if message else "",
                "summary": summary[:600],
                "score": float(sr.score),
                "timestamp": str(getattr(entry, "timestamp", "")),
                "source": sr.source,
                "topics": [getattr(entry, "category", "general")],
            }

        for hit in card_hits:
            eid = hit.get("id") or ""
            if not eid:
                continue
            if eid in by_id and float(hit["score"]) <= float(by_id[eid].get("score", 0)):
                continue
            by_id[eid] = {
                "id": eid,
                "title": hit.get("title") or "",
                "summary": (hit.get("summary") or "")[:600],
                "score": float(hit["score"]),
                "timestamp": hit.get("timestamp") or "",
                "source": hit.get("source") or "card",
                "topics": [hit.get("category") or "general"],
            }

    hits = sorted(by_id.values(), key=lambda h: float(h.get("score", 0) or 0), reverse=True)
    return hits[:top_k]
