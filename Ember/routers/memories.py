from fastapi import APIRouter, Query, Body

from network_graph import load_chain_memory_buckets
from subjective_time import SubjectiveTimeEngine
from name_writeback import write_back_name_if_needed
from card_surfacing import search_cards_hybrid
from memory_group_store import normalize_group_id
from memory_scope import card_group_id
from chain_store import ChainStore
from dashboard_auth import verify_any_password
from utils import MemoryImmutableError, parse_x_meta_input, normalize_project_id
from routers.deps import (
    config,
    logger,
    bucket_mgr,
    dehydrator,
    decay_engine,
    dedup_engine,
    embedding_engine,
    subjective_time,
    ember_store,
    ember_embedding,
    _ok,
    _err,
)

router = APIRouter()


def _project_meta_fields(meta: dict) -> dict:
    """Expose project_id and x_meta on API read responses."""
    return {
        "project_id": meta.get("project_id") or "",
        "x_meta": meta.get("x_meta") if isinstance(meta.get("x_meta"), dict) else {},
    }


@router.post("/api/contextualize")
async def contextualize(payload: dict = Body(...)):
    """
    T4/T5: Run contextualizer on a chunk with its context window.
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


def _project_memory_list_item(b: dict, score: float) -> dict:
    """Project bucket dict to safe list fields for frontend."""
    m = b.get("metadata", {})
    full_body = b.get("content") or ""
    content = full_body[:500]
    preview = full_body[:120].replace("\n", " ").strip()
    if len(full_body) > 120:
        preview += "..."

    return {
        "id": b["id"],
        "name": m.get("name") or b["id"],
        "domain": m.get("domain", []),
        "type": m.get("type", "dynamic"),
        "chain_id": m.get("chain_id"),
        "node_index": m.get("node_index"),
        "valence": m.get("valence"),
        "arousal": m.get("arousal"),
        "importance": m.get("importance"),
        "pinned": m.get("pinned", False),
        "immutable": m.get("immutable", False),
        "resolved": m.get("resolved", False),
        "score": score,
        "last_active": m.get("last_active") or m.get("created"),
        "custom_scores": m.get("custom_scores"),
        "source": m.get("source"),
        "content": content,
        "content_preview": preview,
        "tags": m.get("tags") or [],
        "ref": m.get("ref"),
        "parent_id": m.get("parent_id"),
        "chunk_index": m.get("chunk_index"),
        "chunk_count": m.get("chunk_count"),
        "mode": m.get("mode", "companion"),
        **_project_meta_fields(m),
    }


@router.get("/api/memories")
async def list_memories(
    domain: str | None = Query(None, description="Comma-separated domain filter"),
    interest_min: float | None = Query(None, ge=0, le=1, description="Minimum custom_scores.interest"),
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = Query(None, description="Pagination cursor from previous response"),
    include_archive: bool = Query(False),
    project_id: str | None = Query(None, description="Filter by project_id (T6 index path)"),
):
    """List memories with optional filters. Cursor-paginated; omit cursor for first page."""
    try:
        await decay_engine.ensure_started()

        domain_filter = None
        if domain:
            domain_filter = [d.strip() for d in domain.split(",") if d.strip()]

        norm_pid = normalize_project_id(project_id)
        extra_buckets = None
        chains_cfg = config.get("chains", {}) or {}
        if chains_cfg.get("enabled", True) and not include_archive and not norm_pid:
            extra_buckets = await load_chain_memory_buckets(bucket_mgr, config)

        page = await bucket_mgr.list_paginated(
            limit=limit,
            cursor=cursor,
            include_archive=include_archive,
            domain_filter=domain_filter,
            interest_min=interest_min,
            extra_buckets=extra_buckets,
            score_fn=decay_engine.calculate_score,
            project_id=norm_pid,
        )

        out = []
        for b in page["items"]:
            meta = b.get("metadata", {})
            try:
                score = round(decay_engine.calculate_score(meta), 4)
            except Exception:
                score = 0.0
            out.append(_project_memory_list_item(b, score))

        return _ok({
            "items": out,
            "next_cursor": page.get("next_cursor"),
            "has_more": page.get("has_more", False),
            "total": page.get("total", len(out)),
        })
    except Exception as e:
        logger.exception("list_memories failed")
        return _err(f"list error: {e}", 500)

@router.get("/api/memories/{bucket_id}")
async def get_memory_detail(bucket_id: str):
    """
    Return full details for a single memory bucket.
    Reads the complete .md file (frontmatter metadata + full body content).
    Response shape is consistent with items from GET /api/memories,
    except that the 'content' field contains the complete original text (no truncation).
    Returns 404 if the bucket does not exist.
    """
    try:
        b = await bucket_mgr.get(bucket_id)
        if not b:
            return _err("memory not found", 404)

        m = b.get("metadata", {})
        full_content = b.get("content", "") or ""

        relations_out = []
        for rid in (m.get("relations") or [])[:20]:
            rid = str(rid)
            rb = await bucket_mgr.get(rid)
            rname = rid
            if rb:
                rname = (rb.get("metadata") or {}).get("name") or rid
            relations_out.append({
                "target_id": rid,
                "name": rname,
                "reason": "关联记忆",
            })

        # Return the same projection keys as the list endpoint,
        # but with the FULL untruncated content.
        return _ok({
            "id": b["id"],
            "name": m.get("name") or b["id"],
            "domain": m.get("domain", []),
            "type": m.get("type", "dynamic"),
            "valence": m.get("valence"),
            "arousal": m.get("arousal"),
            "importance": m.get("importance"),
            "pinned": m.get("pinned", False),
            "immutable": m.get("immutable", False),
            "resolved": m.get("resolved", False),
            "digested": m.get("digested", False),
            "last_active": m.get("last_active") or m.get("created"),
            "created": m.get("created"),
            "activation_count": m.get("activation_count", 1),
            "custom_scores": m.get("custom_scores"),
            "correction_notes": m.get("correction_notes"),
            "source": m.get("source"),
            "content": full_content,
            "content_preview": full_content[:120].replace("\n", " ").strip() + ("..." if len(full_content) > 120 else ""),
            "tags": m.get("tags") or [],
            "embedding_text": m.get("embedding_text"),
            "ref": m.get("ref"),
            "parent_id": m.get("parent_id"),
            "chunk_index": m.get("chunk_index"),
            "chunk_count": m.get("chunk_count"),
            "mode": m.get("mode", "companion"),
            "relations": relations_out,
            **_project_meta_fields(m),
        })
    except Exception as e:
        logger.exception("get_memory_detail failed")
        return _err(f"detail error: {e}", 500)

@router.post("/api/memories/purge")
async def purge_memories():
    """TEST ONLY: Delete all bucket files and rebuild bucket_meta index.
    This is the fast path for test_loop cleanup — no pagination, no per-bucket overhead.
    Not exposed in production UI; requires explicit POST."""
    try:
        import os, glob

        deleted = 0
        broken = 0
        rm_dirs = [
            bucket_mgr.dynamic_dir,
            bucket_mgr.knowledge_dir,
            bucket_mgr.permanent_dir,
            bucket_mgr.feel_dir,
        ]
        for d in rm_dirs:
            if not d or not os.path.isdir(d):
                continue
            # Buckets are nested in subdirs (e.g. dynamic/AI/xxx.md)
            for root, dirs, files in os.walk(d):
                for fn in files:
                    if fn.endswith(".md"):
                        fp = os.path.join(root, fn)
                        try:
                            os.remove(fp)
                            deleted += 1
                        except OSError:
                            broken += 1

        # Rebuild meta index from scratch
        if bucket_mgr.meta_index:
            try:
                bucket_mgr.meta_index.rebuild([])
            except Exception as e:
                logger.warning(f"bucket_meta rebuild after purge failed: {e}")
        else:
            # If no meta_index, delete the db file directly
            db_path = os.path.join(bucket_mgr.base_dir, "bucket_meta.db")
            for suffix in ("", "-shm", "-wal"):
                p = db_path + suffix
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass

        logger.info(f"Purge complete: {deleted} deleted, {broken} failed")
        return _ok({
            "status": "purged",
            "deleted": deleted,
            "broken": broken,
        })
    except Exception as e:
        logger.exception("purge_memories failed")
        return _err(f"purge error: {e}", 500)

@router.delete("/api/memories/{bucket_id}")
async def delete_memory(bucket_id: str):
    """Delete a memory bucket and its embedding (REST alias for trace delete=true)."""
    try:
        bucket_id = str(bucket_id or "").strip()
        if not bucket_id:
            return _err("bucket_id is required", 422)
        success = await bucket_mgr.delete(bucket_id)
        if success:
            try:
                embedding_engine.delete_embedding(bucket_id)
            except Exception:
                pass
        if not success:
            return _err("memory not found", 404)
        return _ok({"status": "deleted", "bucket_id": bucket_id})
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("delete_memory failed")
        return _err(f"delete error: {e}", 500)

@router.post("/api/memories/{bucket_id}/immutable")
async def set_memory_immutable(bucket_id: str, payload: dict = Body(...)):
    """Lock or unlock a memory bucket. Requires dashboard password re-verification."""
    try:
        bucket_id = str(bucket_id or "").strip()
        if not bucket_id:
            return _err("bucket_id is required", 422)

        password = str(payload.get("password") or "")
        if not verify_any_password(password, config):
            return _err("invalid password", 401)

        on = bool(payload.get("on", True))
        bucket = await bucket_mgr.get(bucket_id)
        if not bucket:
            return _err("memory not found", 404)

        current = bool((bucket.get("metadata") or {}).get("immutable"))
        if on == current:
            return _ok({"bucket_id": bucket_id, "immutable": on, "status": "unchanged"})

        ok = await bucket_mgr.set_immutable(bucket_id, on)
        if not ok:
            return _err("failed to update immutable flag", 500)

        if not on:
            try:
                from ember_types import EventLogEntry

                entry = EventLogEntry(
                    user_id="dashboard",
                    message=f"immutable_unlock:{bucket_id}",
                    reply=f"Memory bucket {bucket_id} immutable flag cleared",
                    category="personal",
                    importance=0.8,
                )
                await ember_store.save_event(entry)
            except Exception as e:
                logger.warning(f"EventStore log for immutable unlock failed: {e}")

        return _ok({"bucket_id": bucket_id, "immutable": on, "status": "updated"})
    except Exception as e:
        logger.exception("set_memory_immutable failed")
        return _err(f"immutable error: {e}", 500)

@router.post("/api/memories")
async def create_memory(payload: dict = Body(...)):
    """Create a new memory (equivalent to hold semantics, reuses dehydrator + BM.create).

    Optional: project_id (normalized lowercase), x_meta (JSON object, max 8KB, pass-through only).
    """
    try:
        content = (payload.get("content") or "").strip()
        if not content:
            return _err("content is required", 422)

        await decay_engine.ensure_started()

        tags = payload.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]

        importance = max(1, min(10, int(payload.get("importance", 5))))
        pinned = bool(payload.get("pinned", False))
        feel = bool(payload.get("feel", False))
        provided_val = payload.get("valence")
        provided_aro = payload.get("arousal")
        domain = payload.get("domain")
        if isinstance(domain, str):
            domain = [d.strip() for d in domain.split(",") if d.strip()] or None
        name = payload.get("name")
        embedding_text = payload.get("embedding_text")
        mode = SubjectiveTimeEngine.normalize_mode(
            payload.get("mode"),
            fallback=subjective_time.mode,
        )
        created_tick = subjective_time.current_tick_for_memory()

        try:
            x_meta = parse_x_meta_input(payload.get("x_meta"))
        except ValueError as e:
            return _err(str(e), 400)
        norm_project_id = normalize_project_id(payload.get("project_id"))

        # Fill missing emotion via dehydrator (zero cost if disabled in config)
        valence = provided_val
        arousal = provided_aro
        if valence is None or arousal is None:
            try:
                analysis = await dehydrator.analyze(content)
                valence = float(analysis.get("valence", 0.5)) if valence is None else valence
                arousal = float(analysis.get("arousal", 0.3)) if arousal is None else arousal
                if not name:
                    name = analysis.get("suggested_name")
                if not domain:
                    domain = analysis.get("domain")
                if not tags:
                    tags = analysis.get("tags", [])
            except Exception as e:
                logger.warning(f"dehydrator.analyze fallback in create: {e}")
                valence = 0.5 if valence is None else valence
                arousal = 0.3 if arousal is None else arousal

        bucket_type = "feel" if feel else "dynamic"
        bucket_id = await bucket_mgr.create(
            content=content,
            tags=tags or [],
            importance=importance,
            domain=domain,
            valence=float(valence),
            arousal=float(arousal),
            pinned=pinned,
            bucket_type=bucket_type,
            name=name,
            source=payload.get("source"),
            custom_scores=payload.get("custom_scores"),
            mode=mode,
            created_tick=created_tick,
            embedding_text=embedding_text,
            project_id=norm_project_id,
            x_meta=x_meta,
        )

        subjective_time.advance(1)

        # 生成 embedding（后台队列，不阻塞响应）
        embed_text = embedding_text or content  # T3: use embedding_text when available
        try:
            if embedding_engine and embedding_engine.enabled:
                await embedding_engine.enqueue_write(bucket_id, embed_text)
                logger.info(f"Embedding queued for bucket {bucket_id}")
            else:
                logger.warning(f"Embedding skipped for {bucket_id} (engine disabled or no client)")
        except Exception as e:
            logger.warning(f"Embedding enqueue failed for {bucket_id}: {e}")

        dedup_engine.schedule_after_write(bucket_id)

        # ── Name write-back: extract entities from embedding_text ──
        if embedding_text:
            try:
                bucket_obj = await bucket_mgr.get(bucket_id)
                if bucket_obj:
                    await write_back_name_if_needed(bucket_id, bucket_obj, bucket_mgr)
            except Exception:
                pass

        return _ok({"bucket_id": bucket_id, "status": "created"})
    except ValueError as e:
        return _err(str(e), 400)
    except Exception as e:
        logger.exception("create_memory failed")
        return _err(f"create error: {e}", 500)

@router.post("/api/trace")
async def trace(payload: dict = Body(...)):
    """
    Modify metadata / resolved / delete / pinned (matches MCP trace semantics).
    Use -1 / absent / null for "no change". delete=true to remove bucket + embedding.
    """
    try:
        bucket_id = str(payload.get("bucket_id") or "").strip()
        if not bucket_id:
            return _err("bucket_id is required", 422)

        delete = bool(payload.get("delete", False))
        if delete:
            try:
                success = await bucket_mgr.delete(bucket_id)
            except MemoryImmutableError as e:
                return _err(str(e), 403)
            if success:
                try:
                    embedding_engine.delete_embedding(bucket_id)
                except Exception:
                    pass
            return _ok({"status": "deleted" if success else "not_found", "bucket_id": bucket_id})

        bucket = await bucket_mgr.get(bucket_id)
        if not bucket:
            return _err("memory not found", 404)

        updates: dict = {}
        if payload.get("name"):
            updates["name"] = str(payload["name"])
        if payload.get("content"):
            updates["content"] = str(payload["content"])
        if payload.get("domain"):
            d = payload["domain"]
            updates["domain"] = [x.strip() for x in d.split(",")] if isinstance(d, str) else (d or [])
        for k in ("valence", "arousal"):
            v = payload.get(k)
            if isinstance(v, (int, float)) and 0 <= float(v) <= 1:
                updates[k] = float(v)
        imp = payload.get("importance")
        if isinstance(imp, (int, float)) and 1 <= int(imp) <= 10:
            updates["importance"] = int(imp)
        if payload.get("tags") is not None:
            t = payload["tags"]
            if isinstance(t, str):
                updates["tags"] = [x.strip() for x in t.split(",") if x.strip()]
            elif isinstance(t, list):
                updates["tags"] = [str(x).strip() for x in t if str(x).strip()]
            else:
                updates["tags"] = []
        if "ref" in payload:
            ref_val = str(payload.get("ref") or "").strip().lower().removeprefix("ref:")
            updates["ref"] = ref_val if ref_val else ""
        for k in ("resolved", "pinned", "digested"):
            v = payload.get(k)
            if v in (0, 1, True, False):
                updates[k] = bool(v)
                if k == "pinned" and bool(v):
                    updates["importance"] = 10

        if not updates:
            return _ok({"status": "no_change", "message": "no fields supplied for change (use -1/omit for no-op in clients)"})

        # ref="" clears the field via bucket_manager.update(ref="")
        if updates.get("ref") == "":
            updates["ref"] = ""

        try:
            success = await bucket_mgr.update(bucket_id, **updates)
        except MemoryImmutableError as e:
            return _err(str(e), 403)
        if not success:
            return _err("update failed", 500)

        if "content" in updates:
            try:
                await embedding_engine.enqueue_write(bucket_id, updates["content"])
            except Exception:
                pass

        return _ok({
            "status": "updated",
            "bucket_id": bucket_id,
            "changed_fields": list(updates.keys()),
        })
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("trace failed")
        return _err(f"trace error: {e}", 500)

@router.post("/api/memories/{bucket_id}/feedback")
async def memory_feedback(bucket_id: str, payload: dict = Body(...)):
    """
    Memory correction / feedback loop for ordinary memories.

    action: helpful | not_helpful | mark_wrong | merge | split
    - helpful / not_helpful: adjust feedback_score (+0.1 / -0.05) and certainty
    - mark_wrong: stronger penalty, append correction_notes, resolved=true by default
    - merge: requires target_id — merges this memory into target and deletes source
    - split: requires split_content — extracts substring into a new bucket
    """
    try:
        bucket_id = str(bucket_id or "").strip()
        if not bucket_id:
            return _err("bucket_id is required", 422)

        action = payload.get("action")
        if not action:
            return _err("action is required", 422)

        result = await bucket_mgr.apply_memory_feedback(
            bucket_id,
            action,
            notes=payload.get("notes"),
            target_id=payload.get("target_id"),
            split_content=payload.get("split_content"),
            resolved=payload.get("resolved") if "resolved" in payload else None,
        )
        if result.get("error"):
            msg = result["error"]
            status = 404 if "not found" in msg.lower() else 400
            return _err(msg, status)

        if payload.get("action") == "merge":
            try:
                embedding_engine.delete_embedding(bucket_id)
            except Exception:
                pass

        return _ok(result)
    except Exception as e:
        logger.exception("memory_feedback failed")
        return _err(f"feedback error: {e}", 500)


@router.get("/api/recall")
async def recall(limit: int = Query(8, ge=1, le=30)):
    """
    Dashboard-friendly recall / introspection: recent high-decay-score unresolved memories.
    (Not conversation-buffer specific like the MCP context-aware recall.)
    """
    try:
        await decay_engine.ensure_started()
        all_b = await bucket_mgr.list_all(include_archive=False)
        candidates = [
            b for b in all_b
            if not b.get("metadata", {}).get("resolved")
            and b.get("metadata", {}).get("type") not in ("permanent", "feel")
        ]
        scored = sorted(
            candidates,
            key=lambda b: decay_engine.calculate_score(b.get("metadata", {})),
            reverse=True,
        )[:limit]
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
                "importance": m.get("importance"),
                "resolved": m.get("resolved", False),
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
    """Search CardStore memory cards (text + optional embedding)."""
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
