import asyncio
import os

from fastapi import APIRouter, Query, Body, UploadFile, File

from dashboard_auth import verify_any_password
from utils import MemoryImmutableError
from routers.deps import config, logger, _ok, _err, ember_embedding, ember_store

router = APIRouter()
@router.post("/api/import/conversation")
async def import_conversation(payload: dict = Body(default={})):
    """
    Parse imported chat text into a dialogue chain.
    Long imports: slice older turns into memory cards; keep recent turns on chain.
    Does NOT create a chat conversation (user starts seed chat manually).
    """
    try:
        from import_conversation import ImportConversationPipeline

        text = (payload.get("text") or "").strip()
        if not text:
            return _err("text is required", 422)
        title = payload.get("title")
        title_s = title if isinstance(title, str) else None
        apply_slice = payload.get("apply_slice", True)
        if not isinstance(apply_slice, bool):
            apply_slice = bool(apply_slice)
        pipeline = ImportConversationPipeline(config, ember_embedding=ember_embedding)
        mg_label = payload.get("memory_group_label")
        mg_label_s = mg_label if isinstance(mg_label, str) else None
        mg_id = payload.get("memory_group_id")
        mg_id_s = mg_id if isinstance(mg_id, str) else None
        source_ref = payload.get("source_ref")
        source_ref_s = source_ref if isinstance(source_ref, str) else None
        collection_raw = payload.get("collection")
        collection_s = collection_raw if isinstance(collection_raw, str) else None
        result = await pipeline.import_text(
            text,
            title=title_s,
            source=str(payload.get("source") or "import:api"),
            apply_slice=apply_slice,
            memory_group_label=mg_label_s,
            memory_group_id=mg_id_s,
            source_ref=source_ref_s,
            collection=collection_s,
        )
        if result.get("slice_status") in ("pending", "running"):
            result.setdefault("message", "链已创建，记忆段正在后台切片中")
        return _ok(result)
    except ValueError as e:
        return _err(str(e), 422)
    except Exception as e:
        logger.exception("import_conversation failed")
        return _err(f"import conversation error: {e}", 500)

@router.get("/api/memory-groups")
async def list_memory_groups(collection: str = Query("", description="Filter by collection tag")):
    """Memory provenance groups (import batches / source archives)."""
    try:
        from card_store import CardStore
        from chain_store import ChainStore
        from memory_group_store import MemoryGroupStore, ensure_default_live_group
        from memory_vault_helpers import enrich_group_list_item, index_cards_by_chain

        group_store = MemoryGroupStore(config)
        ensure_default_live_group(group_store)
        chain_store = ChainStore(config)
        card_store = CardStore(config)
        groups = group_store.list_all()
        filter_collection = collection.strip()

        def _build_items() -> list[dict]:
            all_cards = card_store.list_all()
            cards_by_chain = index_cards_by_chain(all_cards)
            out = []
            for group in groups:
                if filter_collection:
                    group_coll = str(group.get("collection") or "").strip()
                    if group_coll != filter_collection:
                        continue
                out.append(enrich_group_list_item(group, chain_store, cards_by_chain))
            return out

        items = await asyncio.to_thread(_build_items)
        items.sort(key=lambda x: x.get("updated") or "", reverse=True)
        return _ok({"groups": items})
    except Exception as e:
        logger.exception("list_memory_groups failed")
        return _err(f"list memory groups error: {e}", 500)

@router.patch("/api/memory-groups/{group_id}")
async def update_memory_group_collection(group_id: str, payload: dict = Body(default={})):
    """Update collection tag only (organizational metadata). Other fields are rejected."""
    try:
        from memory_group_store import MemoryGroupStore, is_default_live_group, normalize_group_id

        gid = normalize_group_id(group_id)
        if not gid:
            return _err("memory group id required", 422)
        if is_default_live_group(gid):
            return _err("本地对话组不支持修改 collection", 422)

        allowed = {"collection"}
        extra = set(payload.keys()) - allowed
        if extra:
            return _err(f"only collection may be updated; rejected: {', '.join(sorted(extra))}", 422)
        if "collection" not in payload:
            return _err("collection is required", 422)

        collection_raw = payload.get("collection")
        if collection_raw is not None and not isinstance(collection_raw, str):
            return _err("collection must be a string", 422)

        store = MemoryGroupStore(config)
        group = store.get(gid)
        if not group:
            return _err("memory group not found", 404)

        updated = store.set_collection(gid, collection_raw if isinstance(collection_raw, str) else "")
        return _ok({
            "memory_group_id": gid,
            "collection": str((updated or {}).get("collection") or "").strip(),
        })
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("update_memory_group_collection failed")
        return _err(f"update collection error: {e}", 500)

@router.patch("/api/memory-groups/{group_id}/style-profile")
async def update_memory_group_style_profile(group_id: str, payload: dict = Body(default={})):
    """Manually set or clear a group's tone_anchor (style profile override)."""
    from utils import persona_enabled

    if not persona_enabled(config):
        return _err("persona disabled", 400)
    try:
        from memory_group_store import MemoryGroupStore, is_default_live_group, normalize_group_id
        from persona_analyzer import build_style_profile
        from utils import now_iso

        gid = normalize_group_id(group_id)
        if not gid:
            return _err("memory group id required", 422)
        if is_default_live_group(gid):
            return _err("本地对话组不支持风格画像", 422)

        store = MemoryGroupStore(config)
        group = store.get(gid)
        if not group:
            return _err("memory group not found", 404)

        if payload.get("clear"):
            store.set_style_profile(gid, None)
            updated = store.get(gid)
            return _ok({"memory_group": updated, "style_profile": None})

        tone_anchor = str(payload.get("tone_anchor") or "").strip()
        if not tone_anchor:
            return _err("tone_anchor is required", 422)

        existing = group.get("style_profile") if isinstance(group.get("style_profile"), dict) else {}
        traits = payload.get("traits") if isinstance(payload.get("traits"), dict) else existing.get("traits")
        profile = build_style_profile(
            tone_anchor=tone_anchor,
            traits=traits if isinstance(traits, dict) else {},
            sample_size=int(existing.get("sample_size") or 0),
        )
        profile["analyzed_at"] = existing.get("analyzed_at") or now_iso()
        if payload.get("manual"):
            profile["manual"] = True
        store.set_style_profile(gid, profile)
        updated = store.get(gid)
        return _ok({
            "memory_group": updated,
            "style_profile": updated.get("style_profile") if updated else profile,
        })
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("update_memory_group_style_profile failed")
        return _err(f"update style profile error: {e}", 500)


@router.post("/api/memory-groups")
async def create_memory_group(payload: dict = Body(default={})):
    """Create an empty memory group (e.g. persona-reference-only, no cards)."""
    try:
        from memory_group_store import MemoryGroupStore

        body = payload or {}
        label = str(body.get("label") or "").strip()
        source_kind = str(body.get("source_kind") or "persona_ref").strip() or "persona_ref"
        source_ref = str(body.get("source_ref") or "").strip() or None
        collection = str(body.get("collection") or "").strip() or None
        store = MemoryGroupStore(config)
        group = store.create(
            label or "persona",
            source_kind=source_kind,
            source_ref=source_ref,
            collection=collection,
        )
        return _ok({"memory_group": group})
    except Exception as e:
        logger.exception("create_memory_group failed")
        return _err(f"create memory group error: {e}", 500)


@router.post("/api/memory-groups/{group_id}/style-profile/calibrate")
async def calibrate_memory_group_style_profile(group_id: str, payload: dict = Body(default={})):
    """Run style calibration loop; writes pending report only (does not apply tone_anchor)."""
    from utils import persona_enabled

    if not persona_enabled(config):
        return _err("persona disabled", 400)
    try:
        from memory_group_store import MemoryGroupStore, is_default_live_group, normalize_group_id
        from persona_calibration import run_calibration

        gid = normalize_group_id(group_id)
        if not gid:
            return _err("memory group id required", 422)
        if is_default_live_group(gid):
            return _err("本地对话组不支持风格校准", 422)

        text = str((payload or {}).get("text") or "").strip()
        mode = str((payload or {}).get("mode") or "auto").strip() or "auto"
        persona_speaker = str((payload or {}).get("persona_speaker") or "").strip() or None
        strategy = str((payload or {}).get("strategy") or "").strip() or None
        result = await run_calibration(
            config,
            gid,
            text=text,
            mode=mode,
            persona_speaker=persona_speaker,
            strategy=strategy,
            group_store=MemoryGroupStore(config),
        )
        if not result.get("ok"):
            return _err(result.get("skip_reason") or "calibration failed", int(result.get("status_code") or 422))
        updated = MemoryGroupStore(config).get(gid)
        return _ok({
            "memory_group": updated,
            "style_profile": result.get("style_profile"),
            "calibration": result.get("calibration"),
        })
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("calibrate_memory_group_style_profile failed")
        return _err(f"calibrate style profile error: {e}", 500)


@router.post("/api/persona/sample-preview")
async def preview_persona_sample(payload: dict = Body(default={})):
    """Local-only preview of pasted calibration sample format (#32)."""
    from utils import persona_enabled

    if not persona_enabled(config):
        return _err("persona disabled", 400)
    try:
        from persona_sample_parser import detect_sample_format, parse_sample

        body = payload or {}
        text = str(body.get("text") or "")
        mode = str(body.get("mode") or "auto").strip() or "auto"
        ps = str(body.get("persona_speaker") or "").strip() or None
        detected = detect_sample_format(text)
        parsed = parse_sample(text, persona_speaker=ps, mode=mode)
        rounds = parsed.get("rounds") or []
        segments = parsed.get("segments") or []
        return _ok({
            **detected,
            "warnings": list(dict.fromkeys((detected.get("warnings") or []) + (parsed.get("warnings") or []))),
            "round_count": len(rounds),
            "segment_count": len(segments),
            "corpus_chars": parsed.get("corpus_chars") or detected.get("corpus_chars") or 0,
            "corpus_sufficient": bool(segments) or bool(detected.get("corpus_sufficient")),
        })
    except Exception as e:
        logger.exception("preview_persona_sample failed")
        return _err(f"preview persona sample error: {e}", 500)


@router.post("/api/memory-groups/{group_id}/style-profile/apply")
async def apply_memory_group_style_profile(group_id: str, payload: dict = Body(default={})):
    """Apply or reject a pending calibration report."""
    from utils import persona_enabled

    if not persona_enabled(config):
        return _err("persona disabled", 400)
    try:
        from memory_group_store import MemoryGroupStore, is_default_live_group, normalize_group_id
        from persona_calibration import apply_pending_calibration

        gid = normalize_group_id(group_id)
        if not gid:
            return _err("memory group id required", 422)
        if is_default_live_group(gid):
            return _err("本地对话组不支持风格校准", 422)

        action = str((payload or {}).get("action") or "apply").strip().lower()
        result = apply_pending_calibration(
            config,
            gid,
            action=action,
            group_store=MemoryGroupStore(config),
        )
        if not result.get("ok"):
            return _err(result.get("skip_reason") or "apply failed", int(result.get("status_code") or 422))
        updated = MemoryGroupStore(config).get(gid)
        return _ok({
            "memory_group": updated,
            "style_profile": result.get("style_profile"),
            "action": action,
        })
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("apply_memory_group_style_profile failed")
        return _err(f"apply style profile error: {e}", 500)

@router.get("/api/memory-groups/{group_id}/persona")
async def get_memory_group_persona(group_id: str):
    """Effective persona anchor for a memory group (#28c)."""
    try:
        from memory_group_store import MemoryGroupStore, is_default_live_group, normalize_group_id
        from topic_mode import resolve_persona_anchor_info

        gid = normalize_group_id(group_id)
        if not gid:
            return _err("invalid group id", 422)
        if not is_default_live_group(gid):
            group = MemoryGroupStore(config).get(gid)
            if not group:
                return _err("memory group not found", 404)
        info = resolve_persona_anchor_info(config, gid)
        return _ok({"persona": info, "group_id": gid})
    except Exception as e:
        logger.exception("get_memory_group_persona failed")
        return _err(f"get memory group persona error: {e}", 500)

@router.get("/api/memory-groups/default-live")
async def get_default_live_memory_group():
    """Ensure and return the shared group for in-app chat without explicit import."""
    try:
        from memory_group_store import MemoryGroupStore, ensure_default_live_group

        group = ensure_default_live_group(MemoryGroupStore(config))
        return _ok(group)
    except Exception as e:
        logger.exception("get_default_live_memory_group failed")
        return _err(f"default live group error: {e}", 500)

@router.get("/api/memory-groups/{group_id}/vault")
async def get_memory_group_vault(group_id: str):
    """Full group view: context tails + sliced cards per chain (newest chain first)."""
    try:
        from memory_vault_helpers import build_group_vault

        payload = await asyncio.to_thread(build_group_vault, group_id, config)
        if not payload:
            return _err("memory group not found", 404)
        return _ok(payload)
    except Exception as e:
        logger.exception("get_memory_group_vault failed")
        return _err(f"memory group vault error: {e}", 500)

@router.get("/api/memory-groups/{group_id}/continuation")
async def get_memory_group_continuation(group_id: str):
    """Context-tail dialogue rounds for inline expand on group list."""
    try:
        from memory_vault_helpers import build_group_continuation

        payload = await asyncio.to_thread(build_group_continuation, group_id, config)
        if not payload:
            return _err("memory group not found", 404)
        return _ok(payload)
    except Exception as e:
        logger.exception("get_memory_group_continuation failed")
        return _err(f"memory group continuation error: {e}", 500)

@router.post("/api/chains/{chain_id}/slice")
async def slice_imported_chain(chain_id: str, payload: dict = Body(default={})):
    """Start or retry background LLM topic slice for an imported chain."""
    try:
        import asyncio
        from import_conversation import ImportConversationPipeline

        cid = str(chain_id or "").strip()
        if not cid or cid.startswith("live_"):
            return _err("chain not found", 404)
        use_cache = bool(payload.get("use_cache", False))
        sync = bool(payload.get("sync", False))
        pipeline = ImportConversationPipeline(config, ember_embedding=ember_embedding)
        chain = await asyncio.to_thread(pipeline.chains.get, cid)
        if not chain:
            return _err("chain not found", 404)
        imp = chain.get("import_meta") or {}
        if imp.get("slice_status") == "running":
            return _ok({
                "chain_id": cid,
                "slice_status": "running",
                "message": "切片进行中",
            })
        if sync:
            result = await pipeline.run_slice_now(cid, use_slice_cache=use_cache)
            if result.get("slice_status") == "failed":
                return _err(result.get("slice_error") or "slice failed", 500)
            return _ok(result)
        from bg_tasks import track_background_task

        track_background_task(
            asyncio.create_task(
                pipeline._run_slice_job(cid, use_slice_cache=use_cache)
            )
        )
        return _ok({
            "chain_id": cid,
            "slice_status": "pending",
            "message": "切片已启动，请稍后刷新",
        })
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("slice_imported_chain failed")
        return _err(f"slice chain error: {e}", 500)

@router.post("/api/import/slice/backfill")
async def backfill_import_slices(payload: dict = Body(default={})):
    """Queue serial background slice for all pending/failed import chains."""
    try:
        from chain_store import ChainStore
        from import_conversation import ImportConversationPipeline, find_backfill_slice_targets

        group_id = payload.get("group_id")
        group_id_s = str(group_id).strip() if group_id else None
        raw_statuses = payload.get("statuses")
        if raw_statuses is None:
            statuses = {"pending", "failed"}
        elif isinstance(raw_statuses, list):
            statuses = {str(s) for s in raw_statuses if str(s).strip()}
        else:
            return _err("statuses must be a list", 422)
        if not statuses:
            return _err("statuses must not be empty", 422)

        chains = ChainStore(config)
        targets = await asyncio.to_thread(
            find_backfill_slice_targets, chains, statuses, group_id_s
        )
        chain_ids = [cid for cid, _title, _n, _st in targets]
        if not chain_ids:
            return _ok({"queued": 0, "chain_ids": []})

        pipeline = ImportConversationPipeline(config, ember_embedding=ember_embedding)

        async def _run_serial_backfill() -> None:
            for cid in chain_ids:
                try:
                    await pipeline.run_slice_now(cid)
                except Exception:
                    logger.exception("backfill slice failed chain=%s", cid)

        from bg_tasks import track_background_task

        track_background_task(asyncio.create_task(_run_serial_backfill()))
        return _ok({"queued": len(chain_ids), "chain_ids": chain_ids})
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("backfill_import_slices failed")
        return _err(f"slice backfill error: {e}", 500)

@router.delete("/api/memory-groups/{group_id}/imported-chain")
async def delete_memory_group_imported_chain(group_id: str):
    """Delete imported dialogue chain(s) and sliced cards in a group so it can be re-imported."""
    try:
        from import_conversation import ImportConversationPipeline

        pipeline = ImportConversationPipeline(config, ember_embedding=ember_embedding)
        result = await pipeline.clear_group_import(group_id)
        if not result.get("deleted_chain_ids"):
            return _ok({
                **result,
                "message": "该组没有可删除的导入对话",
            })
        return _ok(result)
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except ValueError as e:
        return _err(str(e), 422)
    except Exception as e:
        logger.exception("delete_memory_group_imported_chain failed")
        return _err(f"delete imported chain error: {e}", 500)

@router.post("/api/memory-groups/{group_id}/immutable")
async def set_memory_group_immutable(group_id: str, payload: dict = Body(...)):
    """Lock or unlock a memory group. Requires dashboard password re-verification."""
    try:
        from memory_group_store import (
            MemoryGroupStore,
            is_default_live_group,
            normalize_group_id,
        )

        gid = normalize_group_id(group_id)
        if not gid:
            return _err("memory group id required", 422)
        if is_default_live_group(gid):
            return _err("默认 live 组不允许锁定", 400)

        password = str(payload.get("password") or "")
        if not verify_any_password(password, config):
            return _err("invalid password", 401)

        on = bool(payload.get("on", True))
        store = MemoryGroupStore(config)
        group = store.get(gid)
        if not group:
            return _err("memory group not found", 404)

        current = bool(group.get("immutable"))
        if on == current:
            return _ok({"memory_group_id": gid, "immutable": on, "status": "unchanged"})

        group["immutable"] = on
        store.save(group)

        if not on:
            try:
                from ember_types import EventLogEntry

                entry = EventLogEntry(
                    user_id="dashboard",
                    message=f"immutable_unlock:{gid}",
                    reply=f"Memory group {gid} immutable flag cleared",
                    category="personal",
                    importance=0.8,
                )
                if ember_store:
                    await ember_store.save_event(entry)
            except Exception as e:
                logger.warning("EventStore log for group immutable unlock failed: %s", e)

        return _ok({"memory_group_id": gid, "immutable": on, "status": "updated"})
    except MemoryImmutableError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("set_memory_group_immutable failed")
        return _err(f"immutable error: {e}", 500)

@router.get("/api/memory-chains")
async def list_memory_chains(group_id: str = Query("", description="Filter by memory group id")):
    """Imported / stored dialogue chains for seed picker and import review."""
    try:
        from chain_store import ChainStore
        from memory_group_store import normalize_group_id

        store = ChainStore(config)
        filter_gid = normalize_group_id(group_id) if group_id.strip() else ""

        def _list_chains() -> list[dict]:
            out: list[dict] = []
            for chain in store.list_all():
                cid = str(chain.get("id") or "")
                if not cid or cid.startswith("live_"):
                    continue
                mg = chain.get("memory_group") or {}
                chain_gid = normalize_group_id(
                    str(mg.get("id") or chain.get("memory_group_id") or "")
                )
                if filter_gid and chain_gid != filter_gid:
                    continue
                nodes = chain.get("nodes") or []
                imp = chain.get("import_meta") or {}
                first_preview = ""
                if nodes:
                    first_preview = str((nodes[0].get("content") or "")).strip().replace("\n", " ")[:160]
                out.append({
                    "id": cid,
                    "chain_id": cid,
                    "title": chain.get("title") or cid,
                    "summary": chain.get("summary") or "",
                    "preview": first_preview,
                    "turn_count": len(nodes),
                    "source": chain.get("source"),
                    "memory_group": mg or None,
                    "memory_group_id": chain_gid or None,
                    "storage_mode": imp.get("storage_mode"),
                    "slice_status": imp.get("slice_status"),
                    "slice_error": imp.get("slice_error"),
                    "keep_recent_turns": imp.get("keep_recent_turns"),
                    "context_tail_from_node": imp.get("context_tail_from_node"),
                    "card_count": imp.get("card_count"),
                    "updated": chain.get("updated"),
                })
            return out

        items = await asyncio.to_thread(_list_chains)
        items.sort(key=lambda x: x.get("updated") or "", reverse=True)
        return _ok({"chains": items})
    except Exception as e:
        logger.exception("list_memory_chains failed")
        return _err(f"list memory chains error: {e}", 500)

@router.get("/api/memory-segments")
async def list_memory_segments(group_id: str = Query("", description="Filter by memory group id")):
    """Imported memory segments (segment_group) for seed conversation picker."""
    try:
        from card_store import CardStore

        store = CardStore(config)
        gid = group_id.strip() or None
        items = await asyncio.to_thread(store.list_segments, memory_group_id=gid)
        return _ok({"segments": items})
    except Exception as e:
        logger.exception("list_memory_segments failed")
        return _err(f"list memory segments error: {e}", 500)

@router.get("/api/cards")
async def list_cards():
    """List LLM-sliced memory cards for seed conversation picker."""
    try:
        from card_store import CardStore

        store = CardStore(config)

        def _list_cards() -> list[dict]:
            out: list[dict] = []
            for cid in store.list_ids():
                if cid.startswith("_"):
                    continue
                card = store.get(cid)
                if not card:
                    continue
                out.append({
                    "id": card.get("id") or cid,
                    "title": card.get("title") or "",
                    "summary": card.get("summary") or "",
                    "category": card.get("category") or "未分类",
                    "timeline_order": card.get("timeline_order"),
                    "topic_labels": card.get("topic_labels") or [],
                })
            out.sort(
                key=lambda x: (
                    x.get("timeline_order") is None,
                    x.get("timeline_order") if x.get("timeline_order") is not None else 0,
                    x.get("title") or "",
                )
            )
            return out

        items = await asyncio.to_thread(_list_cards)
        return _ok({"cards": items})
    except Exception as e:
        logger.exception("list_cards failed")
        return _err(f"list cards error: {e}", 500)

@router.get("/api/cards/{card_id}")
async def get_card(card_id: str):
    """Single v3 memory card for detail panel / surfacing ref drill-down."""
    try:
        from card_store import CardStore
        from memory_vault_helpers import _card_importance

        cid = str(card_id or "").strip()
        if not cid or cid.startswith("_"):
            return _err("card not found", 404)
        store = CardStore(config)
        card = await asyncio.to_thread(store.get, cid)
        if not card:
            return _err("card not found", 404)
        beats = card.get("beats") or []
        return _ok({
            "card": {
                "id": card.get("id") or cid,
                "title": card.get("title") or "",
                "summary": card.get("summary") or "",
                "excerpt": card.get("excerpt") or "",
                "category": card.get("category") or "未分类",
                "timeline_order": card.get("timeline_order"),
                "topic_labels": card.get("topic_labels") or [],
                "chain_id": card.get("chain_id"),
                "node_start": card.get("node_start"),
                "node_end": card.get("node_end"),
                "importance": _card_importance(card),
                "score": card.get("score"),
                "source_at": card.get("source_at") or None,
                "created": card.get("created") or None,
                "updated": card.get("updated") or None,
                "beats": [
                    {"node_index": b.get("node_index"), "note": b.get("note") or ""}
                    for b in beats[:12]
                    if isinstance(b, dict)
                ],
                "prev_card_id": card.get("prev_card_id"),
                "next_card_id": card.get("next_card_id"),
                "segment_group": card.get("segment_group"),
                "segment_index": card.get("segment_index"),
                "segment_total": card.get("segment_total"),
            }
        })
    except Exception as e:
        logger.exception("get_card failed")
        return _err(f"get card error: {e}", 500)


@router.post("/api/import/batch")
async def batch_import_directory(payload: dict = Body(...)):
    """
    Import an entire export directory (auto-detect format).
    Supports: claude_export ({conversations.json, memories.json, users.json}).

    Body: {"dir_path": "D:/AI/记录/batch-xxx", "apply_slice": true}
    """
    try:
        dir_path = str(payload.get("dir_path") or "").strip()
        if not dir_path:
            return _err("dir_path is required", 422)
        if not os.path.isdir(dir_path):
            return _err(f"Directory not found: {dir_path}", 404)

        apply_slice = bool(payload.get("apply_slice", True))
        collection_raw = payload.get("collection")
        collection_s = collection_raw if isinstance(collection_raw, str) else None

        from import_batch import BatchImporter
        importer = BatchImporter(config, ember_embedding=ember_embedding)
        result = await importer.import_directory(
            dir_path, apply_slice=apply_slice, collection=collection_s,
        )
        return _ok(result)
    except Exception as e:
        logger.exception("batch_import_directory failed")
        return _err(f"batch import error: {e}", 500)


@router.post("/api/import/batch/upload")
async def batch_upload_files(
    files: list[UploadFile] = File(...),
    apply_slice: bool = Body(True),
    collection: str | None = Body(None),
):
    """Upload a folder of export files directly via multipart form."""
    import tempfile, shutil
    tmpdir = None
    try:
        if not files:
            return _err("No files provided", 422)
        tmpdir = tempfile.mkdtemp(prefix="ember_import_")
        for f in files:
            rel = (f.filename or "").replace("\\", "/")
            dest = os.path.join(tmpdir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(await f.read())
        from import_batch import BatchImporter
        importer = BatchImporter(config, ember_embedding=ember_embedding)
        result = await importer.import_directory(
            tmpdir, apply_slice=bool(apply_slice), collection=collection,
        )
        return _ok(result)
    except Exception as e:
        logger.exception("batch_upload_files failed")
        return _err(f"batch upload error: {e}", 500)
    finally:
        if tmpdir and os.path.isdir(tmpdir):
            shutil.rmtree(tmpdir, ignore_errors=True)
