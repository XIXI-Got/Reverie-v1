from attachment_store import store_attachment, resolve_attachment_path
from fastapi import APIRouter, Query, Body, UploadFile, File
from fastapi.responses import StreamingResponse, FileResponse

from routers import deps
from routers.deps import (
    config,
    logger,
    conversation_store,
    _ok,
    _err,
)

router = APIRouter()
@router.get("/api/conversations")
async def list_conversations():
    try:
        items = await conversation_store.list_summaries()
        return _ok({"conversations": items})
    except Exception as e:
        logger.exception("list_conversations failed")
        return _err(f"list conversations error: {e}", 500)

@router.get("/api/conversations/search")
async def search_conversations(q: str = Query("", description="Search query")):
    try:
        items = await conversation_store.search(q)
        return _ok({"conversations": items})
    except Exception as e:
        logger.exception("search_conversations failed")
        return _err(f"search conversations error: {e}", 500)

@router.post("/api/conversations")
async def create_conversation(payload: dict = Body(default={})):
    try:
        title = payload.get("title")
        title_s = title if isinstance(title, str) else None
        raw_segments = (
            payload.get("segment_groups")
            or payload.get("segment_ids")
            or payload.get("seeded_segment_groups")
        )
        raw_group_ids = payload.get("memory_group_ids")
        if raw_group_ids is None and payload.get("memory_group_id"):
            raw_group_ids = [payload.get("memory_group_id")]
        # None = not specified (auto-assign), [] = explicitly no group (blank)
        memory_group_ids = None
        if raw_group_ids is not None and isinstance(raw_group_ids, list):
            memory_group_ids = [str(x).strip() for x in raw_group_ids if str(x).strip()] or []

        if raw_segments and isinstance(raw_segments, list):
            segment_groups = [str(x).strip() for x in raw_segments if str(x).strip()]
            conv = await conversation_store.create(
                title=title_s,
                seeded_segment_groups=segment_groups,
                memory_group_ids=memory_group_ids,
            )
        else:
            raw_ids = payload.get("card_ids") or payload.get("seeded_card_ids")
            if raw_ids and isinstance(raw_ids, list):
                card_ids = [str(x).strip() for x in raw_ids if str(x).strip()]
                conv = await conversation_store.create(
                    title=title_s,
                    seeded_card_ids=card_ids,
                    memory_group_ids=memory_group_ids,
                )
            else:
                conv = await conversation_store.create(
                    title=title_s,
                    memory_group_ids=memory_group_ids,
                )
        return _ok(conv)
    except Exception as e:
        logger.exception("create_conversation failed")
        return _err(f"create conversation error: {e}", 500)

@router.get("/api/conversations/{conversation_id}")
async def get_conversation(conversation_id: str):
    try:
        conv = await conversation_store.get(conversation_id)
        if not conv:
            return _err("conversation not found", 404)
        return _ok(conv)
    except Exception as e:
        logger.exception("get_conversation failed")
        return _err(f"get conversation error: {e}", 500)

@router.delete("/api/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str):
    try:
        ok = await conversation_store.delete(conversation_id)
        if not ok:
            return _err("conversation not found", 404)
        from live_card_bridge import clear_state

        clear_state(conversation_id)
        return _ok({"status": "deleted", "id": conversation_id})
    except Exception as e:
        logger.exception("delete_conversation failed")
        return _err(f"delete conversation error: {e}", 500)

@router.patch("/api/conversations/{conversation_id}")
async def patch_conversation(conversation_id: str, payload: dict = Body(...)):
    """Update per-conversation settings (show_thinking, depth) or title."""
    try:
        if "title" in payload:
            conv = await conversation_store.update_title(
                conversation_id, str(payload.get("title") or "")
            )
            if not conv:
                return _err("conversation not found", 404)
            return _ok(conv)

        settings = {}
        if "show_thinking" in payload:
            settings["show_thinking"] = bool(payload["show_thinking"])
        if "depth" in payload and payload["depth"] in ("fast", "standard", "deep"):
            settings["depth"] = payload["depth"]
        if "auto_surface" in payload:
            settings["auto_surface"] = bool(payload["auto_surface"])
        if "max_output_tokens" in payload:
            try:
                settings["max_output_tokens"] = max(0, min(32768, int(payload["max_output_tokens"])))
            except (TypeError, ValueError):
                pass
        if settings:
            conv = await conversation_store.update_settings(conversation_id, settings)
            if not conv:
                return _err("conversation not found", 404)
            return _ok(conv)
        return _err(
            "no supported fields in payload (title, show_thinking, depth, auto_surface, max_output_tokens)",
            422,
        )
    except Exception as e:
        logger.exception("patch_conversation failed")
        return _err(f"patch conversation error: {e}", 500)

@router.post("/api/conversations/{conversation_id}/clear")
async def clear_conversation(conversation_id: str):
    """Clear all messages in a conversation (keep title and settings)."""
    try:
        conv = await conversation_store.clear_messages(conversation_id)
        if not conv:
            return _err("conversation not found", 404)
        return _ok(conv)
    except Exception as e:
        logger.exception("clear_conversation failed")
        return _err(f"clear conversation error: {e}", 500)

@router.post("/api/conversations/{conversation_id}/attachments")
async def upload_chat_attachment(conversation_id: str, file: UploadFile = File(...)):
    """Upload a file attachment for the conversation (max 50MB)."""
    try:
        conv = await conversation_store.get(conversation_id)
        if not conv:
            return _err("conversation not found", 404)
        raw = await file.read()
        if not raw:
            return _err("empty file", 422)
        meta = store_attachment(
            config.get("buckets_dir", "buckets"),
            conversation_id,
            file.filename or "upload",
            raw,
            file.content_type,
        )
        return _ok(meta)
    except ValueError as e:
        return _err(str(e), 422)
    except Exception as e:
        logger.exception("upload_chat_attachment failed")
        return _err(f"upload error: {e}", 500)

@router.get("/api/attachments/{attachment_id}")
async def get_chat_attachment(attachment_id: str):
    """Serve a stored chat attachment."""
    resolved = resolve_attachment_path(config.get("buckets_dir", "buckets"), attachment_id)
    if not resolved:
        return _err("attachment not found", 404)
    meta, path = resolved
    return FileResponse(
        path,
        media_type=meta.get("mime_type") or "application/octet-stream",
        filename=meta.get("filename") or attachment_id,
    )

@router.post("/api/conversations/{conversation_id}/messages")
async def send_message(conversation_id: str, payload: dict = Body(...)):
    """Stream assistant reply via Server-Sent Events."""
    content = (payload.get("content") or "").strip()
    show_thinking = bool(payload.get("show_thinking", False))
    depth = str(payload.get("depth") or "standard")
    try:
        max_output_tokens = int(payload.get("max_output_tokens") or 0)
    except (TypeError, ValueError):
        max_output_tokens = 0
    auto_surface = payload.get("auto_surface")
    attachment_ids = payload.get("attachment_ids") or []
    if not isinstance(attachment_ids, list):
        attachment_ids = []

    buckets_dir = config.get("buckets_dir", "buckets")
    attachments: list[dict] = []
    for aid in attachment_ids:
        aid_str = str(aid).strip()
        if not aid_str:
            continue
        resolved = resolve_attachment_path(buckets_dir, aid_str)
        if not resolved:
            continue
        meta, _path = resolved
        if meta.get("conversation_id") != conversation_id:
            continue
        attachments.append({
            "id": meta["id"],
            "filename": meta.get("filename"),
            "mime_type": meta.get("mime_type"),
            "size": meta.get("size"),
            "url": meta.get("url"),
        })

    if not content and not attachments:
        return _err("content or attachment_ids required", 422)

    client_message_id = str(payload.get("client_message_id") or "").strip() or None

    # Auto-surface: persist per-conversation override before streaming
    if auto_surface is not None:
        try:
            await conversation_store.update_settings(
                conversation_id, {"auto_surface": bool(auto_surface)},
            )
        except Exception:
            pass

    async def event_stream():
        async for line in deps.chat_engine.stream_reply(
            conversation_id,
            content,
            show_thinking=show_thinking,
            depth=depth,
            attachments=attachments or None,
            client_message_id=client_message_id,
            max_output_tokens=max_output_tokens,
        ):
            yield line

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
