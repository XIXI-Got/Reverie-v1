from fastapi import APIRouter, Body

import asyncio

from card_surfacing import _card_search_hit, CardSurfacing
from routers.memories import _project_meta_fields, _surfacing_hit_to_api
from utils import normalize_project_id
from routers.deps import (
    config,
    logger,
    surfacing_hub,
    card_decay,
    subjective_time,
    query_expander,
    llm_reranker,
    ember_store,
    ember_embedding,
    memory_service,
    _ok,
    _err,
)

router = APIRouter()

_RETIRED_BREATH_MODES = frozenset({
    "importance",
    "importance_min",
    "project_replay",
    "surfacing",
    "feel",
    "query",
    "search",
})


@router.post("/api/breath")
async def breath(payload: dict = Body(...)):
    """Card-track retrieval / surfacing (modes: default emerge, for_chat)."""
    try:
        mode = str(payload.get("mode") or "emerge").strip().lower()
        if mode in _RETIRED_BREATH_MODES:
            return _err("mode retired", 400)

        if card_decay:
            await card_decay.ensure_started()
        subjective_time.advance(1)

        query = (payload.get("query") or "").strip()
        project_id = normalize_project_id(payload.get("project_id"))
        top_k = max(1, min(int(payload.get("top_k", 20)), 50))

        user_id = str(payload.get("user_id") or "").strip()
        if user_id:
            try:
                imp = await ember_store.impressions.get_impression(user_id)
                profile_name = str(getattr(imp, "name", None) or "").strip() if imp else ""
                config.setdefault("memory_match", {})["profile_name"] = profile_name
            except Exception as e:
                logger.debug("profile_name resolve failed for %r: %s", user_id, e)
                config.setdefault("memory_match", {})["profile_name"] = ""

        if mode == "for_chat":
            data = await memory_service.breath_data(
                query,
                for_chat=True,
                top_k=top_k,
                project_id=project_id,
            )
            lines = data.get("lines") or []
            hits = [
                {
                    "id": f"line_{i}",
                    "content": line,
                    "content_preview": line[:120],
                }
                for i, line in enumerate(lines)
            ]
            return _ok({
                "mode": data.get("mode", "chat_query"),
                "query": query,
                "hits": hits,
            })

        if not query:
            data = await memory_service.breath_data(
                query,
                max_results=top_k,
                project_id=project_id,
            )
            lines = (data.get("pinned_lines") or []) + (data.get("dynamic_lines") or [])
            if not lines and data.get("lines"):
                lines = data.get("lines") or []
            hits = []
            for i, line in enumerate(lines[:top_k]):
                hits.append({
                    "id": f"emerge_{i}",
                    "name": line[:40],
                    "content_preview": line[:120],
                    "content": line,
                    "score": 0.0,
                    "project_id": project_id,
                })
            return _ok({
                "mode": data.get("mode", "surfacing"),
                "project_id": project_id or None,
                "hits": hits,
            })

        use_cognitive = bool(payload.get("use_cognitive", False)) and ember_store is not None
        match_mode = payload.get("match_mode")
        use_active = bool(payload.get("use_active_query", True))

        if use_active:
            expanded_queries: list[str] = []
            if query_expander.enabled:
                try:
                    expanded_queries = await query_expander.expand(query)
                except Exception as e:
                    logger.warning("Query expansion failed (silent): %s", e)

            if use_cognitive:
                raw_hits = await _breath_cognitive(
                    ember_store, config, ember_embedding, query, expanded_queries, top_k,
                )
            else:
                raw_hits = await _search_cards_offloop(
                    query, config, ember_embedding=ember_embedding, limit=top_k,
                )
                if expanded_queries:
                    by_id = {h["id"]: h for h in raw_hits}
                    for eq in expanded_queries:
                        try:
                            eq_hits = await _search_cards_offloop(
                                eq, config, ember_embedding=ember_embedding, limit=top_k,
                            )
                            for h in eq_hits:
                                bid = h.get("id", "")
                                if bid in by_id:
                                    if float(h.get("score", 0)) > float(by_id[bid].get("score", 0)):
                                        by_id[bid] = h
                                else:
                                    by_id[bid] = h
                        except Exception as e:
                            logger.warning("Expanded card search failed for %r: %s", eq, e)
                    raw_hits = sorted(
                        by_id.values(), key=lambda h: float(h.get("score", 0) or 0), reverse=True,
                    )

            if llm_reranker.enabled and raw_hits and query.strip():
                try:
                    reranked = await llm_reranker.rerank(query, raw_hits)
                    if reranked:
                        raw_hits = reranked
                except Exception as e:
                    logger.warning("LLM rerank failed (silent): %s", e)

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
            req_cfg["chains"] = {
                **(config.get("chains") or {}),
                "extraction_sort": payload["extraction_sort"],
            }
        domain = payload.get("domain")
        if isinstance(domain, str):
            domain = [d.strip() for d in domain.split(",") if d.strip()] or None

        matches = await surfacing_hub.search(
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
        hits = [_surfacing_hit_to_api(m) for m in matches]
        return _ok({"mode": "search", "query": query, "hits": hits})
    except Exception as e:
        logger.exception("breath failed")
        return _err(f"breath error: {e}", 500)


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
            logger.warning("Card embedding search failed: %s", e)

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
            logger.warning("Cognitive search failed for %r: %s", q, e)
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
