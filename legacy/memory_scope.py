# ============================================================
# Module: Memory scope helpers (memory_scope.py)
# Per-conversation memory group access control for surfacing.
# ============================================================

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from memory_group_store import MemoryGroupStore, normalize_group_id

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


def attach_scope_to_surfacing_config(config: dict, conv: dict | None) -> dict:
    """Copy conversation memory_scope into surfacing_session for card filtering."""
    cfg = dict(config)
    session = dict(cfg.get("surfacing_session") or {})
    scope_ids = scope_group_ids_from_conv(conv)
    if scope_ids:
        session["memory_scope"] = {"group_ids": sorted(scope_ids)}
    cfg["surfacing_session"] = session
    return cfg
