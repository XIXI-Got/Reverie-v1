# ============================================================
# Memory group vault helpers — list summaries + group detail payloads
# ============================================================

from __future__ import annotations

import re
from typing import Any

from card_store import CardStore
from chain_store import ChainStore
from memory_group_store import MemoryGroupStore, normalize_group_id


def _chain_group_id(chain: dict) -> str:
    mg = chain.get("memory_group") or {}
    return normalize_group_id(str(mg.get("id") or chain.get("memory_group_id") or ""))


def _opening_snippet(chain: dict, *, max_len: int = 120) -> str:
    nodes = chain.get("nodes") or []
    if not nodes:
        return ""
    text = str((nodes[0].get("content") or "")).strip().replace("\n", " ")
    if len(text) > max_len:
        return text[: max_len - 1] + "…"
    return text


_ROLE_LINE_RE = re.compile(r"^\[(?:用户|助手|user|assistant)\]\s*", re.I)


def _strip_role_markers(text: str) -> str:
    parts: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        parts.append(_ROLE_LINE_RE.sub("", line).strip())
    return " ".join(p for p in parts if p)


def _first_user_snippet(chain: dict, *, max_len: int = 72) -> str:
    """First user utterance without [用户]/[助手] role tags."""
    for node in chain.get("nodes") or []:
        content = str(node.get("content") or "").strip()
        if not content:
            continue
        for block in re.split(r"\n\n+", content):
            block = block.strip()
            if not block:
                continue
            if block.startswith("[用户]") or block.lower().startswith("[user]"):
                text = _strip_role_markers(block)
                if text:
                    if len(text) > max_len:
                        return text[: max_len - 1].rstrip() + "…"
                    return text
        fallback = _strip_role_markers(content.replace("\n", " "))
        if fallback:
            if len(fallback) > max_len:
                return fallback[: max_len - 1].rstrip() + "…"
            return fallback
    return ""


def _sort_cards(cards: list[dict]) -> list[dict]:
    cards.sort(
        key=lambda c: (
            int(c.get("timeline_order") or 0),
            int(c.get("segment_index") or 0),
            int(c.get("node_start") or 0),
            str(c.get("title") or ""),
        )
    )
    return cards


def index_cards_by_chain(all_cards: list[dict]) -> dict[str, list[dict]]:
    """Build chain_id → cards lookup for O(1) per-chain access."""
    by_chain: dict[str, list[dict]] = {}
    for card in all_cards:
        cid = str(card.get("chain_id") or "").strip()
        if cid:
            by_chain.setdefault(cid, []).append(card)
    for cards in by_chain.values():
        _sort_cards(cards)
    return by_chain


def _group_preview_text(
    chains: list[dict],
    cards_by_chain: dict[str, list[dict]],
    *,
    max_len: int = 72,
) -> str:
    """Prefer card title, else first clean user line from newest chain."""
    for chain in chains:
        cid = str(chain.get("id") or "")
        cards = cards_by_chain.get(cid, [])
        for card in cards:
            title = str(card.get("title") or "").strip()
            if title:
                if len(title) > max_len:
                    return title[: max_len - 1].rstrip() + "…"
                return title
    for chain in chains:
        snippet = _first_user_snippet(chain, max_len=max_len)
        if snippet:
            return snippet
    title = str((chains[0].get("title") or "")).strip() if chains else ""
    if title and title not in ("新对话", "会话链"):
        if len(title) > max_len:
            return title[: max_len - 1].rstrip() + "…"
        return title
    return ""


def _group_turn_count(chains: list[dict]) -> int:
    return sum(len(c.get("nodes") or []) for c in chains)


def _tail_turn_nodes(chain: dict) -> list[dict]:
    nodes = chain.get("nodes") or []
    if not nodes:
        return []
    imp = chain.get("import_meta") or {}
    storage_mode = str(imp.get("storage_mode") or "")
    slice_status = str(imp.get("slice_status") or "")

    if storage_mode == "full" or slice_status == "skipped":
        return list(nodes)

    tail_from = imp.get("context_tail_from_node")
    if tail_from is not None:
        start = int(tail_from)
        return [n for n in nodes if int(n.get("index") or 0) >= start]

    keep = int(imp.get("keep_recent_turns") or 0)
    if keep > 0:
        return nodes[-keep:] if len(nodes) > keep else list(nodes)
    return []


def _format_turns(turns: list[dict]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for n in turns:
        content = str(n.get("content") or "").strip()
        if not content:
            continue
        out.append({
            "index": int(n.get("index") or 0),
            "role": str(n.get("role") or "unknown"),
            "content": content,
        })
    return out


def _cards_for_chain(
    card_store: CardStore,
    chain_id: str,
    *,
    cards_by_chain: dict[str, list[dict]] | None = None,
) -> list[dict]:
    cid = str(chain_id or "").strip()
    if not cid:
        return []
    if cards_by_chain is not None:
        return list(cards_by_chain.get(cid, []))
    cards = [c for c in card_store.list_all() if str(c.get("chain_id") or "") == cid]
    return _sort_cards(cards)


def _card_importance(card: dict) -> float:
    raw = card.get("importance")
    try:
        val = float(raw) if raw is not None else 0.5
    except (TypeError, ValueError):
        val = 0.5
    # Legacy 1–10 scale → 0–1
    if val > 1.0:
        val = val / 10.0
    return round(max(0.0, min(1.0, val)), 4)


def _card_summary(card: dict) -> dict[str, Any]:
    return {
        "id": card.get("id"),
        "title": card.get("title") or "",
        "summary": card.get("summary") or "",
        "category": card.get("category") or "未分类",
        "topic_labels": card.get("topic_labels") or [],
        "timeline_order": card.get("timeline_order"),
        "node_start": card.get("node_start"),
        "node_end": card.get("node_end"),
        "chain_id": card.get("chain_id"),
        "importance": _card_importance(card),
        "score": card.get("score"),
        "source_at": card.get("source_at") or None,
        "created": card.get("created") or None,
        "updated": card.get("updated") or None,
    }


def _chain_memory_count(chain: dict, cards: list[dict]) -> int:
    imp = chain.get("import_meta") or {}
    storage_mode = str(imp.get("storage_mode") or "")
    slice_status = str(imp.get("slice_status") or "")
    tail = _tail_turn_nodes(chain)
    card_n = len(cards) if cards else int(imp.get("card_count") or 0)

    if storage_mode == "full" or slice_status == "skipped":
        nodes = chain.get("nodes") or []
        if card_n:
            return card_n + len(tail)
        return len(nodes) if nodes else 1
    return card_n + len(tail)


def _ordered_group_chains(
    group: dict,
    chain_store: ChainStore,
    *,
    filter_gid: str = "",
) -> list[dict]:
    """Newest imported chain first (last registered in group.chain_ids)."""
    chain_ids = list(group.get("chain_ids") or [])
    chains: list[dict] = []
    seen: set[str] = set()
    for cid in reversed(chain_ids):
        cid_s = str(cid).strip()
        if not cid_s or cid_s in seen:
            continue
        chain = chain_store.get(cid_s)
        if not chain:
            continue
        if filter_gid and _chain_group_id(chain) != filter_gid:
            continue
        seen.add(cid_s)
        chains.append(chain)

    if chains:
        return chains

    # Fallback when chain_ids index is stale
    gid = normalize_group_id(str(group.get("id") or ""))
    fallback: list[dict] = []
    for chain in chain_store.list_all():
        cid = str(chain.get("id") or "")
        if not cid:
            continue
        # Live chains: only include if their memory_group_id matches
        if cid.startswith("live_"):
            live_mg = chain.get("memory_group_id") or ""
            if normalize_group_id(live_mg) != gid:
                continue
        elif _chain_group_id(chain) != gid:
            continue
        fallback.append(chain)
    fallback.sort(key=lambda c: c.get("updated") or c.get("created") or "", reverse=True)
    return fallback


def enrich_group_list_item(
    group: dict,
    chain_store: ChainStore,
    cards_by_chain: dict[str, list[dict]],
) -> dict[str, Any]:
    gid = normalize_group_id(str(group.get("id") or ""))
    chains = _ordered_group_chains(group, chain_store, filter_gid=gid)
    preview = ""
    memory_count = 0
    card_count = 0
    if chains:
        preview = _group_preview_text(chains, cards_by_chain)
        for chain in chains:
            cid = str(chain.get("id") or "")
            cards = cards_by_chain.get(cid, [])
            card_count += len(cards)
            memory_count += _chain_memory_count(chain, cards)

    item: dict[str, Any] = {
        "id": group.get("id"),
        "label": group.get("label") or group.get("id"),
        "collection": str(group.get("collection") or "").strip(),
        "source_kind": group.get("source_kind"),
        "source_ref": group.get("source_ref"),
        "chain_count": group.get("chain_count") or len(chains),
        "turn_count": _group_turn_count(chains),
        "card_count": card_count,
        "preview": preview,
        "memory_count": memory_count,
        "created": group.get("created"),
        "updated": group.get("updated"),
        "immutable": bool(group.get("immutable")),
    }
    sp = group.get("style_profile")
    if isinstance(sp, dict) and str(sp.get("tone_anchor") or "").strip():
        item["style_profile"] = sp
    return item


def build_group_vault(
    group_id: str,
    config: dict | None = None,
) -> dict[str, Any] | None:
    gid = normalize_group_id(group_id)
    if not gid:
        return None
    groups = MemoryGroupStore(config)
    chain_store = ChainStore(config)
    card_store = CardStore(config)
    group = groups.get(gid)
    if not group:
        return None

    chains_out: list[dict[str, Any]] = []
    memory_count = 0
    for chain in _ordered_group_chains(group, chain_store, filter_gid=gid):
        cid = str(chain.get("id") or "")
        imp = chain.get("import_meta") or {}
        cards = _cards_for_chain(card_store, cid)
        tail_turns = _format_turns(_tail_turn_nodes(chain))
        count = _chain_memory_count(chain, cards)
        memory_count += count
        tail_text = "\n\n".join(
            f"[{t['role']}] {t['content']}" for t in tail_turns
        )
        chains_out.append({
            "id": cid,
            "chain_id": cid,
            "title": chain.get("title") or cid,
            "updated": chain.get("updated"),
            "slice_status": imp.get("slice_status"),
            "slice_error": imp.get("slice_error"),
            "storage_mode": imp.get("storage_mode"),
            "turn_count": len(chain.get("nodes") or []),
            "memory_count": count,
            "context_tail": {
                "turns": tail_turns,
                "preview": tail_text[:480] + ("…" if len(tail_text) > 480 else ""),
                "text": tail_text,
            },
            "cards": [_card_summary(c) for c in cards],
        })

    return {
        "group": {
            "id": group.get("id"),
            "label": group.get("label") or group.get("id"),
            "source_kind": group.get("source_kind"),
            "source_ref": group.get("source_ref"),
            "chain_count": len(chains_out),
            "memory_count": memory_count,
            "created": group.get("created"),
            "updated": group.get("updated"),
        },
        "chains": chains_out,
    }


def build_group_continuation(group_id: str, config: dict | None = None) -> dict[str, Any] | None:
    vault = build_group_vault(group_id, config)
    if not vault:
        return None
    chains = []
    for ch in vault.get("chains") or []:
        ctx = ch.get("context_tail") or {}
        chains.append({
            "id": ch.get("id"),
            "title": ch.get("title"),
            "turns": ctx.get("turns") or [],
        })
    return {
        "group_id": vault["group"]["id"],
        "chains": chains,
    }
