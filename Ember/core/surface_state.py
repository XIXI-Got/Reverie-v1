# ============================================================
# Module: Surface state (surface_state.py)
# Session-level memory surfacing: persist layer1, fade on topic switch.
# ============================================================

from __future__ import annotations

import re
from typing import Any

from memory_match import keywords_for_search


def _cards_cfg(config: dict) -> dict:
    return config.get("cards", {}) or {}


def _surf_cfg(config: dict) -> dict:
    return config.get("surfacing", {}) or {}


def get_surface_state(conv: dict | None) -> dict | None:
    if not conv:
        return None
    raw = conv.get("surface_state")
    return raw if isinstance(raw, dict) else None


def persist_turns(config: dict) -> int:
    return max(1, int(_surf_cfg(config).get("surface_persist_turns", 5)))


def persist_grace_turns(config: dict) -> int:
    """Without trigger words, still persist within this many turns from topic start."""
    return max(1, int(_surf_cfg(config).get("surface_persist_grace_turns", 2)))


def fuzzy_group_min_cards(config: dict) -> int:
    return max(2, int(_cards_cfg(config).get("fuzzy_group_min_cards", 3)))


def extract_topic_keys(query: str, *, extra: list[str] | None = None, config: dict | None = None) -> list[str]:
    keys = [k for k in keywords_for_search(query, "fuzzy", config=config) if len(k) >= 2]
    if extra:
        keys.extend(extra)
    return list(dict.fromkeys(keys))


def wants_layer2(query: str) -> bool:
    from chain_surfacing import (
        is_continuation_query,
        is_detail_query,
        is_retrospective_query,
    )
    return bool(
        is_retrospective_query(query)
        or is_detail_query(query)
        or is_continuation_query(query)
    )


def wants_emotion_line(query: str) -> bool:
    from chain_surfacing import is_emotion_intent_query
    return is_emotion_intent_query(query)


def _groups_from_cards(cards: list[dict]) -> dict[str, list[dict]]:
    buckets: dict[str, list[dict]] = {}
    for card in cards:
        g = str(card.get("segment_group") or card.get("id") or "solo")
        buckets.setdefault(g, []).append(card)
    for g in buckets:
        buckets[g].sort(key=lambda c: int(c.get("timeline_order") or c.get("node_start") or 0))
    return buckets


def pick_fuzzy_group(
    scored: list[tuple[int, dict]],
    config: dict,
) -> tuple[str, list[dict]] | None:
    """If enough cards match, return (segment_group, cards) for fuzzy layer1."""
    min_n = fuzzy_group_min_cards(config)
    if len(scored) < min_n:
        return None
    cards = [c for _, c in scored]
    groups = _groups_from_cards(cards)
    best_g = ""
    best_list: list[dict] = []
    for g, lst in groups.items():
        if len(lst) > len(best_list):
            best_g = g
            best_list = lst
    if len(best_list) >= min_n:
        return best_g, best_list
    if len(scored) >= min_n:
        return "multi", cards
    return None


def topic_switch_detected(
    state: dict,
    scored: list[tuple[int, dict]],
    query: str,
    continuity: dict | None,
    config: dict,
) -> bool:
    from card_surfacing import _score_card_title_labels

    if not state:
        return False
    switch_min = int(_cards_cfg(config).get("topic_switch_min_score", 18))
    if not scored or int(scored[0][0]) < switch_min:
        return False

    anchor = scored[0][1]
    new_card = str(anchor.get("id") or "")
    new_group = str(anchor.get("segment_group") or "")
    old_mode = state.get("mode")
    old_card = str(state.get("card_id") or "")
    old_group = str(state.get("segment_group") or "")

    label_hit = _score_card_title_labels(anchor, query, config) >= 30
    if not label_hit and int(scored[0][0]) < switch_min + 8:
        return False

    if old_mode == "group" and new_group and old_group and new_group != old_group:
        return True
    if old_card and new_card and old_card != new_card:
        if old_mode != "group":
            return True
        old_ids = set(state.get("card_ids") or [])
        if new_card not in old_ids:
            return True
    cont = continuity or {}
    if old_card and cont.get("card_id") and str(cont["card_id"]) != old_card:
        if new_card and str(cont["card_id"]) != new_card:
            return True
    return False


def topic_still_active(
    state: dict,
    query: str,
    message_count: int,
    continuity: dict | None,
    scored: list[tuple[int, dict]],
    config: dict,
) -> bool:
    if not state:
        return False
    started = int(state.get("started_message_count") or 0)
    if message_count - started > persist_turns(config):
        return False
    if topic_switch_detected(state, scored, query, continuity, config):
        return False

    q_keys = set(extract_topic_keys(query, config=config))
    saved = set(state.get("topic_keys") or [])
    if q_keys & saved:
        return True

    from chain_surfacing import is_continuation_query
    if is_continuation_query(query):
        return True

    cont = continuity or {}
    if state.get("card_id") and cont.get("card_id") == state.get("card_id"):
        return True

    state_ids = set(state.get("card_ids") or [])
    if state_ids and scored:
        for score, card in scored:
            if card.get("id") in state_ids and int(score) >= 8:
                return True

    age = message_count - started
    if age <= persist_grace_turns(config):
        return True

    return False


def build_state_from_hit(
    hit: dict,
    *,
    message_count: int,
    topic_keys: list[str],
    layer1_compact: str,
    emotion_line: str = "",
) -> dict[str, Any]:
    return {
        "mode": hit.get("surface_mode") or "precise",
        "card_id": hit.get("card_id"),
        "card_ids": hit.get("card_ids") or ([hit["card_id"]] if hit.get("card_id") else []),
        "segment_group": hit.get("segment_group"),
        "about": hit.get("about") or hit.get("name"),
        "topic_keys": topic_keys,
        "layer1_compact": layer1_compact,
        "emotion_line": emotion_line,
        "started_message_count": message_count,
        "last_refresh_message_count": message_count,
        "popup_done": True,
    }


def refresh_state_turn(state: dict, message_count: int, *, silent: bool = False) -> dict:
    out = dict(state)
    if not silent:
        out["last_refresh_message_count"] = message_count
    return out
