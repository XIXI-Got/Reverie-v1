# ============================================================
# Module: Memory scope helpers (memory_scope.py)
# Per-conversation memory group access control for surfacing.
# ============================================================

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from memory_group_store import MemoryGroupStore, normalize_group_id
from utils import normalize_project_id

if TYPE_CHECKING:
    from card_store import CardStore
    from chain_store import ChainStore


def scope_group_ids_from_conv(conv: dict | None) -> set[str] | None:
    """Return allowed memory group ids for a conversation, or None if unset."""
    if not conv:
        return None
    scope = conv.get("memory_scope") or {}
    ids = [
        normalize_group_id(str(x))
        for x in (scope.get("group_ids") or [])
        if normalize_group_id(str(x))
    ]
    return set(ids) if ids else None


def scope_group_ids_from_config(config: dict | None) -> set[str] | None:
    session = (config or {}).get("surfacing_session") or {}
    scope = session.get("memory_scope") or {}
    ids = [
        normalize_group_id(str(x))
        for x in (scope.get("group_ids") or [])
        if normalize_group_id(str(x))
    ]
    return set(ids) if ids else None


def card_group_id(card: dict | None, chain_store: "ChainStore | None" = None) -> str:
    if not card:
        return ""
    gid = normalize_group_id(str(card.get("memory_group_id") or ""))
    if gid:
        return gid
    chain_id = str(card.get("chain_id") or "").strip()
    if not chain_id or not chain_store:
        return ""
    chain = chain_store.get(chain_id)
    if not chain:
        return ""
    mg = chain.get("memory_group") or {}
    return normalize_group_id(str(mg.get("id") or chain.get("memory_group_id") or ""))


def card_in_scope(
    card: dict,
    scope_ids: set[str] | None,
    *,
    chain_store: "ChainStore | None" = None,
) -> bool:
    if not scope_ids:
        return True
    return card_group_id(card, chain_store) in scope_ids


def resolve_group_ids_from_cards(
    card_store: "CardStore",
    card_ids: list[str],
) -> list[str]:
    from chain_store import ChainStore

    chains = ChainStore(card_store.config)
    seen: set[str] = set()
    out: list[str] = []
    for cid in card_ids:
        card = card_store.get(str(cid))
        if not card:
            continue
        gid = card_group_id(card, chains)
        if gid and gid not in seen:
            seen.add(gid)
            out.append(gid)
    return out


def resolve_group_ids_from_segments(
    card_store: "CardStore",
    segment_groups: list[str],
) -> list[str]:
    from chain_store import ChainStore

    chains = ChainStore(card_store.config)
    seen: set[str] = set()
    out: list[str] = []
    for sg in segment_groups:
        for card in card_store.cards_in_group(str(sg)):
            gid = card_group_id(card, chains)
            if gid and gid not in seen:
                seen.add(gid)
                out.append(gid)
    return out


def resolve_group_ids_from_chain(chain: dict | None) -> list[str]:
    if not chain:
        return []
    mg = chain.get("memory_group") or {}
    gid = normalize_group_id(str(mg.get("id") or chain.get("memory_group_id") or ""))
    return [gid] if gid else []


def conversation_mode(conv: dict | None) -> str:
    mode = str((conv or {}).get("mode") or "chat").strip().lower()
    return "project" if mode == "project" else "chat"


def conversation_project_id(conv: dict | None) -> str:
    if conversation_mode(conv) != "project":
        return ""
    return normalize_project_id((conv or {}).get("project_id"))


def item_project_id(item: dict | None) -> str:
    if not item:
        return ""
    meta = item.get("metadata") or {}
    return normalize_project_id(
        item.get("project_id") or meta.get("project_id") or ""
    )


def memory_in_project_scope(item: dict | None, conv: dict | None) -> bool:
    """Chat mode sees only unscoped memories; project mode sees only that project."""
    pid = item_project_id(item)
    if conversation_mode(conv) == "project":
        bound = conversation_project_id(conv)
        return bool(bound) and pid == bound
    return not pid


def card_in_project_scope(card: dict, config: dict | None) -> bool:
    session = (config or {}).get("surfacing_session") or {}
    if "conversation_mode" not in session:
        return True
    mode = str(session.get("conversation_mode") or "chat").strip().lower()
    bound = normalize_project_id(session.get("project_id"))
    pid = item_project_id(card)
    if mode == "project":
        return bool(bound) and pid == bound
    return not pid


def attach_scope_to_surfacing_config(config: dict, conv: dict | None) -> dict:
    """Copy conversation memory_scope into surfacing_session for card filtering."""
    cfg = dict(config)
    session = dict(cfg.get("surfacing_session") or {})
    scope_ids = scope_group_ids_from_conv(conv)
    if scope_ids:
        session["memory_scope"] = {"group_ids": sorted(scope_ids)}
    session["conversation_mode"] = conversation_mode(conv)
    session["project_id"] = conversation_project_id(conv)
    cfg["surfacing_session"] = session
    return cfg
