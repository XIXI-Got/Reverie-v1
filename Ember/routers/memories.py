from fastapi import APIRouter, Query, Body

from card_surfacing import search_cards_hybrid
from memory_group_store import normalize_group_id
from memory_scope import card_group_id
from chain_store import ChainStore
from dashboard_auth import verify_any_password
from network_graph import load_chain_network_sources
from utils import MemoryImmutableError, normalize_project_id
from routers.deps import (
    config,
    logger,
    card_store,
    memory_service,
    dehydrator,
    subjective_time,
    ember_store,
    ember_embedding,
    card_decay,
    _ok,
    _err,
)

router = APIRouter()


def _project_meta_fields(meta: dict) -> dict:
    """Expose project_id on API read responses."""
    return {
        "project_id": meta.get("project_id") or "",
    }


def _importance_out(raw) -> int | float:
    if isinstance(raw, (int, float)):
        f = float(raw)
        if f <= 1.0:
            return int(round(f * 10))
        return int(f) if isinstance(raw, int) or raw == int(raw) else f
    return 5


def _card_to_list_item(card: dict) -> dict:
    full_body = str(card.get("excerpt") or card.get("content") or card.get("summary") or "")
    preview = full_body[:120].replace("\n", " ").strip()
    if len(full_body) > 120:
        preview += "..."
    cat = str(card.get("category") or "未分类")
    labels = list(card.get("topic_labels") or [])
    title = str(card.get("title") or card.get("id") or "")
    score = round(float(card.get("score") or card.get("importance") or 0), 4)
    return {
        "id": card["id"],
        "name": title,
        "title": title,
        "domain": [cat],
        "category": cat,
        "type": "card",
        "chain_id": card.get("chain_id"),
        "node_index": card.get("node_index"),
        "valence": 0.5,
        "arousal": 0.3,
        "importance": _importance_out(card.get("importance")),
        "pinned": bool(card.get("pinned")),
        "immutable": bool(card.get("immutable")),
        "resolved": False,
        "score": score,
        "last_active": card.get("updated") or card.get("created"),
        "custom_scores": card.get("custom_scores"),
        "source": card.get("source"),
        "content": full_body[:500],
        "content_preview": preview,
        "tags": labels,
        "topic_labels": labels,
        "ref": None,
        "parent_id": None,
        "chunk_index": None,
        "chunk_count": None,
        "mode": card.get("mode", "companion"),
        "project_id": card.get("project_id") or "",
    }


def _chain_bucket_to_list_item(record: dict) -> dict:
    meta = record.get("metadata") or {}
    full_body = record.get("content") or ""
    preview = full_body[:120].replace("\n", " ").strip()
    if len(full_body) > 120:
        preview += "..."
    bid = record.get("id") or meta.get("id")
    name = meta.get("name") or bid
    domain = meta.get("domain") or ["未分类"]
    return {
        "id": bid,
        "name": name,
        "title": name,
        "domain": domain,
        "category": str(domain[0]) if isinstance(domain, list) and domain else "未分类",
        "type": "chain",
        "chain_id": meta.get("chain_id"),
        "node_index": meta.get("node_index"),
        "valence": 0.5,
        "arousal": 0.3,
        "importance": meta.get("importance", 5),
        "pinned": False,
        "immutable": False,
        "resolved": False,
        "score": 0.5,
        "last_active": None,
        "custom_scores": None,
        "source": "chain",
        "content": full_body[:500],
        "content_preview": preview,
        "tags": [],
        "topic_labels": [],
        "ref": meta.get("ref"),
        "parent_id": None,
        "chunk_index": None,
        "chunk_count": None,
        "mode": "companion",
        "project_id": "",
    }


def _surfacing_hit_to_api(m: dict) -> dict:
    meta = m.get("metadata") or {}
    body = m.get("content") or m.get("summary") or ""
    preview = body[:120].replace("\n", " ").strip()
    if len(body) > 120:
        preview += "..."
    cid = m.get("card_id") or m.get("id") or ""
    title = m.get("title") or meta.get("name") or cid
    cat = m.get("category") or (meta.get("domain") or ["未分类"])
    domain = cat if isinstance(cat, list) else [str(cat)]
    return {
        "id": cid,
        "name": title,
        "domain": domain,
        "retrieval_score": m.get("retrieval_score"),
        "cosine_score": m.get("cosine_score"),
        "score": m.get("score") or m.get("retrieval_score"),
        "valence": meta.get("valence", 0.5),
        "arousal": meta.get("arousal", 0.3),
        "last_active": meta.get("last_active"),
        "vector_match": m.get("vector_match", False),
        "type": meta.get("type") or "card",
        "content_preview": preview,
        "content": body,
        **_project_meta_fields({**meta, "project_id": m.get("project_id")}),
    }


def _find_chain_node(node_id: str) -> tuple[dict | None, dict | None]:
    cs = ChainStore(config)
    for chain in cs.list_all():
        for node in chain.get("nodes") or []:
            if str(node.get("legacy_bucket_id") or "") == node_id:
                return chain, node
    return None, None


def _collect_list_items(
    *,
    domain_filter: list[str] | None,
    interest_min: float | None,
    project_id: str,
    include_chain_nodes: bool,
) -> list[dict]:
    items: list[dict] = []
    for card in card_store.list_all():
        if project_id and normalize_project_id(card.get("project_id")) != project_id:
            continue
        cat = str(card.get("category") or "未分类")
        if domain_filter and cat not in domain_filter:
            continue
        if interest_min is not None:
            interest = float((card.get("custom_scores") or {}).get("interest", 0) or 0)
            if interest < interest_min:
                continue
        items.append(_card_to_list_item(card))

    if include_chain_nodes and not project_id:
        chain_buckets, _ = load_chain_network_sources(config)
        seen = {x["id"] for x in items}
        for cb in chain_buckets:
            bid = cb.get("id")
            if bid and bid not in seen:
                items.append(_chain_bucket_to_list_item(cb))
                seen.add(bid)

    items.sort(
        key=lambda x: (float(x.get("score") or 0), str(x.get("id"))),
        reverse=True,
    )
    return items


@router.post("/api/contextualize")
async def contextualize(payload: dict = Body(...)):
    """
    [eval] T4/T5: Run contextualizer on a chunk with its context window.
    Returns context_blurb string for chunk-mode embedding.
    """
    try:
        context_window = (payload.get("context_window") or "").strip()
        chunk_content = (payload.get("chunk_content") or "").strip()
        if not chunk_content:
            return _err("chunk_content is required", 422)
        chunking_cfg = config.get("chunking", {}).get("contextual", {})
        blurb = await dehydrator.run_contextualizer(
            context_window=context_window,
            chunk_content=chunk_content,
            chunking_config=chunking_cfg,
        )
        return _ok({"context_blurb": blurb})
    except Exception as e:
        logger.exception("contextualize failed")
        return _err(f"contextualize error: {e}", 500)



@router.get("/api/memories")
async def list_memories(
    domain: str | None = Query(None, description="Comma-separated domain filter"),
    interest_min: float | None = Query(None, ge=0, le=1, description="Minimum custom_scores.interest"),
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = Query(None, description="Pagination cursor from previous response"),
    include_archive: bool = Query(False),
    project_id: str | None = Query(None, description="Filter by project_id (T6 index path)"),
):
    """List memory cards (and optional chain nodes). Cursor = numeric offset string."""
    try:
        del include_archive
        if card_decay:
            await card_decay.ensure_started()
        domain_filter = None
        if domain:
            domain_filter = [d.strip() for d in domain.split(",") if d.strip()]
        norm_pid = normalize_project_id(project_id)
        chains_cfg = config.get("chains", {}) or {}
        include_chain = bool(chains_cfg.get("enabled", True)) and not norm_pid
        all_items = _collect_list_items(
            domain_filter=domain_filter,
            interest_min=interest_min,
            project_id=norm_pid,
            include_chain_nodes=include_chain,
        )
        start = 0
        if cursor:
            try:
                start = max(0, int(cursor))
            except ValueError:
                start = 0
        page = all_items[start : start + limit]
        nxt = start + limit
        return _ok({
            "items": page,
            "next_cursor": str(nxt) if nxt < len(all_items) else None,
            "has_more": nxt < len(all_items),
            "total": len(all_items),
        })
    except Exception as e:
        logger.exception("list_memories failed")
        return _err(f"list error: {e}", 500)


@router.get("/api/memories/{memory_id}")
async def get_memory_detail(memory_id: str):
    """Single card or chain-node detail (full content)."""
    try:
        memory_id = str(memory_id or "").strip()
        card = card_store.get(memory_id)
        if card:
            full = str(card.get("excerpt") or card.get("content") or card.get("summary") or "")
            cat = str(card.get("category") or "未分类")
            labels = list(card.get("topic_labels") or [])
            title = str(card.get("title") or memory_id)
            return _ok({
                "id": memory_id,
                "name": title,
                "title": title,
                "domain": [cat],
                "category": cat,
                "type": "card",
                "chain_id": card.get("chain_id"),
                "valence": 0.5,
                "arousal": 0.3,
                "importance": _importance_out(card.get("importance")),
                "pinned": bool(card.get("pinned")),
                "immutable": bool(card.get("immutable")),
                "resolved": False,
                "digested": False,
                "last_active": card.get("updated") or card.get("created"),
                "created": card.get("created"),
                "activation_count": 1,
                "custom_scores": card.get("custom_scores"),
                "correction_notes": card.get("correction_notes"),
                "source": card.get("source"),
                "content": full,
                "content_preview": full[:120].replace("\n", " ").strip()
                + ("..." if len(full) > 120 else ""),
                "tags": labels,
                "topic_labels": labels,
                "embedding_text": None,
                "ref": None,
                "parent_id": None,
                "chunk_index": None,
                "chunk_count": None,
                "mode": card.get("mode", "companion"),
                "relations": [],
                "project_id": card.get("project_id") or "",
            })

        _chain, node = _find_chain_node(memory_id)
        if node:
            full = str(node.get("content") or "")
            topics = node.get("topics") or ["未分类"]
            name = node.get("legacy_name") or f"节点{node.get('index', '?')}"
            topics_list = topics if isinstance(topics, list) else [str(topics)]
            return _ok({
                "id": memory_id,
                "name": name,
                "title": name,
                "domain": topics_list,
                "category": str(topics_list[0]) if topics_list else "未分类",
                "type": "chain",
                "chain_id": (_chain or {}).get("id"),
                "node_index": node.get("index"),
                "valence": 0.5,
                "arousal": 0.3,
                "importance": node.get("importance", 5),
                "pinned": False,
                "immutable": False,
                "resolved": False,
                "digested": False,
                "content": full,
                "content_preview": full[:120].replace("\n", " ").strip()
                + ("..." if len(full) > 120 else ""),
                "tags": [],
                "relations": [],
                "project_id": "",
            })
        return _err("memory not found", 404)
    except Exception as e:
        logger.exception("get_memory_detail failed")
        return _err(f"detail error: {e}", 500)


@router.post("/api/memories/purge")
async def purge_memories():
    """[ops] TEST ONLY: wipe lab card store (refused on live buckets_dir)."""
    try:
        from lab_store import is_lab_store, wipe_lab_store

        if not is_lab_store(config):
            return _err("purge only allowed on lab store; use POST /api/lab/wipe", 403)
        result = wipe_lab_store(str(config.get("buckets_dir") or ""))
        return _ok({"status": "purged", **result})
    except Exception as e:
        logger.exception("purge_memories failed")
        return _err(f"purge error: {e}", 500)


@router.delete("/api/memories/{memory_id}")
async def delete_memory(memory_id: str):
    try:
        memory_id = str(memory_id or "").strip()
        if not memory_id:
            return _err("memory id is required", 422)
        data = await memory_service.trace_data(
            card_id=memory_id, delete=True, for_chat=False,
        )
        if data.get("mode") == "deleted":
            return _ok({"status": "deleted", "bucket_id": memory_id, "card_id": memory_id})
        if data.get("mode") == "forbidden":
            return _err(data.get("message", "forbidden"), 403)
        return _err("memory not found", 404)
    except Exception as e:
        logger.exception("delete_memory failed")
        return _err(f"delete error: {e}", 500)


@router.post("/api/memories/{memory_id}/immutable")
async def set_memory_immutable(memory_id: str, payload: dict = Body(...)):
    try:
        memory_id = str(memory_id or "").strip()
        if not memory_id:
            return _err("memory id is required", 422)
        password = str(payload.get("password") or "")
        if not verify_any_password(password, config):
            return _err("invalid password", 401)
        on = bool(payload.get("on", True))
        card = card_store.get(memory_id)
        if not card:
            return _err("memory not found", 404)
        current = bool(card.get("immutable"))
        if on == current:
            return _ok({
                "bucket_id": memory_id,
                "card_id": memory_id,
                "immutable": on,
                "status": "unchanged",
            })
        card["immutable"] = on
        card_store.save(card)
        if not on:
            try:
                from ember_types import EventLogEntry

                entry = EventLogEntry(
                    user_id="dashboard",
                    message=f"immutable_unlock:{memory_id}",
                    reply=f"Memory card {memory_id} immutable flag cleared",
                    category="personal",
                    importance=0.8,
                )
                if ember_store:
                    await ember_store.save_event(entry)
            except Exception as e:
                logger.warning("EventStore log for immutable unlock failed: %s", e)
        return _ok({
            "bucket_id": memory_id,
            "card_id": memory_id,
            "immutable": on,
            "status": "updated",
        })
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("set_memory_immutable failed")
        return _err(f"immutable error: {e}", 500)


@router.post("/api/memories")
async def create_memory(payload: dict = Body(...)):
    try:
        content = (payload.get("content") or "").strip()
        if not content:
            return _err("content is required", 422)
        tags = payload.get("tags") or []
        tag_str = tags if isinstance(tags, str) else ",".join(str(t) for t in tags)
        importance = max(1, min(10, int(payload.get("importance", 5))))
        pinned = bool(payload.get("pinned", False))
        norm_project_id = normalize_project_id(payload.get("project_id"))
        result = await memory_service.hold_data(
            content,
            tags=tag_str,
            importance=importance,
            pinned=pinned,
            project_id=norm_project_id,
            for_chat=False,
        )
        if result.get("mode") == "error":
            return _err(result.get("message", "create failed"), 400)
        if result.get("mode") == "digest_cards":
            first = (result.get("results") or [{}])[0]
            cid = first.get("card_id") or first.get("bucket_id")
        else:
            cid = result.get("card_id") or result.get("bucket_id") or result.get("result_name")
        subjective_time.advance(1)
        return _ok({"bucket_id": cid, "card_id": cid, "status": "created"})
    except Exception as e:
        logger.exception("create_memory failed")
        return _err(f"create error: {e}", 500)


@router.post("/api/trace")
async def trace(payload: dict = Body(...)):
    try:
        cid = str(payload.get("card_id") or payload.get("bucket_id") or "").strip()
        if not cid:
            return _err("card_id or bucket_id is required", 422)
        imp_raw = payload.get("importance")
        imp = int(imp_raw) if isinstance(imp_raw, (int, float)) and 1 <= int(imp_raw) <= 10 else -1
        pin_raw = payload.get("pinned")
        pinned = int(pin_raw) if pin_raw in (0, 1) else -1
        data = await memory_service.trace_data(
            card_id=cid,
            content=str(payload["content"]) if payload.get("content") else "",
            importance=imp,
            pinned=pinned,
            delete=bool(payload.get("delete", False)),
            for_chat=False,
        )
        mode = data.get("mode")
        if mode == "error":
            return _err(data.get("message", "trace failed"), 400)
        if mode == "forbidden":
            return _err(data.get("message", "forbidden"), 403)
        if mode == "not_found":
            return _err("memory not found", 404)
        if mode == "deleted":
            return _ok({"status": "deleted", "bucket_id": cid, "card_id": cid})
        if mode == "noop":
            return _ok({"status": "no_change", "message": data.get("message")})
        if mode == "updated":
            return _ok({
                "status": "updated",
                "bucket_id": cid,
                "card_id": cid,
                "changed_fields": data.get("fields") or list((data.get("updates") or {}).keys()),
            })
        return _err("trace failed", 500)
    except Exception as e:
        logger.exception("trace failed")
        return _err(f"trace error: {e}", 500)


@router.get("/api/recall")
async def recall(limit: int = Query(8, ge=1, le=30)):
    """[eval] Recent-card introspection (MCP recall mirror; scripts / diagnostics)."""
    try:
        data = await memory_service.recall_data()
        if data.get("mode") == "empty":
            return _ok({"mode": "recall", "hits": [], "count": 0})
        if data.get("mode") == "error":
            return _err(data.get("message", "recall failed"), 500)
        parts = (data.get("parts") or [])[:limit]
        hits = []
        for part in parts:
            cat = part.get("category") or "未分类"
            domain = [cat] if isinstance(cat, str) else list(cat)
            hits.append({
                "id": part.get("card_id") or part.get("bucket_id"),
                "name": part.get("name") or part.get("title"),
                "domain": domain,
                "score": round(float(part.get("score") or 0), 4),
                "valence": 0.5,
                "arousal": 0.3,
                "last_active": part.get("created"),
                "importance": part.get("importance"),
                "resolved": False,
            })
        return _ok({"mode": "recall", "hits": hits, "count": len(hits)})
    except Exception as e:
        logger.exception("recall failed")
        return _err(f"recall error: {e}", 500)

@router.get("/api/cards/search")
async def search_cards(
    q: str = Query("", description="Search query"),
    memory_group_id: str = Query(
        "",
        description="Filter cards by memory group (buckets use project_id; cards use memory_group_id)",
    ),
):
    """[eval] Search CardStore memory cards (text + optional embedding)."""
    try:
        hits = await search_cards_hybrid(
            q,
            config,
            ember_embedding=ember_embedding,
            limit=20,
        )
        filter_gid = normalize_group_id(memory_group_id) if memory_group_id else ""
        if filter_gid:
            chain_store = ChainStore(config)
            hits = [
                h for h in hits
                if normalize_group_id(str(h.get("memory_group_id") or "")) == filter_gid
                or card_group_id(
                    {"id": h.get("id"), "chain_id": h.get("chain_id"), "memory_group_id": h.get("memory_group_id")},
                    chain_store,
                ) == filter_gid
            ]
        cards = [
            {
                "id": h["id"],
                "title": h["title"],
                "summary": h["summary"],
                "category": h["category"],
                "keywords": h.get("keywords") or [],
                "timestamp": h.get("timestamp") or "",
                "score": round(float(h["score"]), 4),
                "source": h.get("source") or "card",
                "memory_group_id": h.get("memory_group_id"),
            }
            for h in hits
        ]
        return _ok({"results": cards, "count": len(cards), "source": "cardstore"})
    except Exception as e:
        logger.exception("search_cards failed")
        return _err(f"search cards error: {e}", 500)
