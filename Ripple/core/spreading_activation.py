# ============================================================
# Module: Spreading Activation (spreading_activation.py)
#
# Reverie v2/v3: graph-traversal surfacing via BFS activation spread.
# Seed nodes retrieved by BM25+cosine hybrid spread activation along
# multi-type edges via BFS. Multi-source activation stacks; decay per hop.
#
# v3 Edge types:
#   chain_next    (0.6) -- prev/next card chain (undirected)
#   segment       (0.8) -- same segment_group
#   source_shared (0.6) -- shared source_event_ids
#   similarity    (0.7) -- embedding cosine top-k
#   relation      (1.0) -- legacy sleep relations (old path only)
#
# v3 Features:
#   - Adaptive decay factor per graph density (Phase 2.1)
#   - Diversity re-rank at output (Phase 2.2)
#   - Source paths exposed for explainability (Phase 2.3)
# ============================================================

from __future__ import annotations

import logging
from collections import deque
from typing import TYPE_CHECKING, Any

from network_graph import _canonical_pair, resolve_network_thresholds
from wander_types import EdgeTypeWeights, ActivationNode, ActivationResult

if TYPE_CHECKING:
    from bucket_manager import BucketManager
    from embedding_engine import EmbeddingEngine
    from cognitive_store import CognitiveStore
    from cognitive_embedding import CognitiveEmbeddingStore

logger = logging.getLogger("reverie.spreading_activation")


def _sa_cfg(config: dict) -> dict:
    return config.get("spreading_activation", {}) or {}


# ---------------------------------------------------------------
# Edge graph builders
# ---------------------------------------------------------------

def _edge_graph_by_id(buckets: list[dict]) -> dict[str, set[str]]:
    """LEGACY: Build adjacency from sleep relations (old BucketManager path)."""
    adj: dict[str, set[str]] = {}
    node_ids: set[str] = {
        b.get("id", b.get("bucket_id", ""))
        for b in buckets
        if b.get("id") or b.get("bucket_id")
    }
    node_ids.discard("")
    for b in buckets:
        bid = b.get("id") or b.get("bucket_id", "")
        if not bid or bid not in node_ids:
            continue
        adj.setdefault(bid, set())
        meta = b.get("metadata") or {}
        for rid in meta.get("relations") or []:
            rid = str(rid).strip()
            if rid and rid in node_ids and rid != bid:
                adj[bid].add(rid)
                adj.setdefault(rid, set()).add(bid)
    return adj


async def _build_multi_edge_graph(
    cognitive_store: "CognitiveStore",
    cognitive_embedding: "CognitiveEmbeddingStore | None",
    config: dict,
) -> dict[str, dict[str, list[tuple[str, float]]]]:
    """Build multi-type edge graph from CognitiveStore summaries.

    Returns {kind: {node_id: [(neighbor_id, edge_weight), ...]}} where kind is
    one of chain_next, segment, source_shared, similarity.
    All edges are UNDIRECTED.
    """
    edge_weights = EdgeTypeWeights.from_config(_sa_cfg(config))
    max_neighbors = int(config.get("network", {}).get("max_neighbors_per_node", 5))
    thresholds = resolve_network_thresholds(config)
    sim_th = thresholds["similarity_threshold"]

    adj: dict[str, dict[str, list[tuple[str, float]]]] = {
        k: {} for k in ("chain_next", "segment", "source_shared", "similarity")
    }

    try:
        import sqlite3 as _sq
        conn = _sq.connect(cognitive_store.summaries.db_path)
        rows = conn.execute(
            "SELECT summary_id, chain_id, segment_group, prev_card_id, next_card_id, "
            "source_event_ids_json, title FROM summaries"
        ).fetchall()
        conn.close()
    except Exception as e:
        logger.warning("Failed to load summaries for edge graph: %s", e)
        return adj

    import json
    cards: list[dict] = []
    for r in rows:
        src = []
        try:
            src = json.loads(r[5] or "[]") if r[5] else []
        except Exception:
            pass
        cards.append({
            "id": r[0], "chain_id": r[1], "segment_group": r[2] or "",
            "prev_card_id": r[3], "next_card_id": r[4],
            "source_event_ids": src, "title": r[6] or "",
        })

    card_ids = {c["id"] for c in cards}

    # 1. chain_next edges (prev/next merged to undirected)
    for card in cards:
        nid = card["id"]
        neighbors: set[str] = set()
        if card["prev_card_id"] and card["prev_card_id"] in card_ids:
            neighbors.add(card["prev_card_id"])
        if card["next_card_id"] and card["next_card_id"] in card_ids:
            neighbors.add(card["next_card_id"])
        for nb in neighbors:
            adj["chain_next"].setdefault(nid, []).append((nb, edge_weights.chain_next))

    # 2. segment edges (same segment_group)
    by_segment: dict[str, list[str]] = {}
    for card in cards:
        sg = card["segment_group"]
        if sg:
            by_segment.setdefault(sg, []).append(card["id"])
    for sg, members in by_segment.items():
        if len(members) <= 1:
            continue
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                adj["segment"].setdefault(a, []).append((b, edge_weights.segment))
                adj["segment"].setdefault(b, []).append((a, edge_weights.segment))

    # 3. source_shared edges
    by_source: dict[str, set[str]] = {}
    for card in cards:
        for evt_id in card["source_event_ids"]:
            by_source.setdefault(evt_id, set()).add(card["id"])
    for evt_id, member_set in by_source.items():
        members = list(member_set)
        if len(members) <= 1:
            continue
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                adj["source_shared"].setdefault(a, []).append(
                    (b, edge_weights.source_shared))
                adj["source_shared"].setdefault(b, []).append(
                    (a, edge_weights.source_shared))

    # 4. similarity edges (embedding cosine top-k)
    if cognitive_embedding and cognitive_embedding.enabled:
        all_ids = await cognitive_embedding.list_all_ids(item_type="summary")
        emb_id_list = [eid for eid, _ in all_ids if eid in card_ids]
        if len(emb_id_list) >= 2:
            batch_embs = await cognitive_embedding.get_embeddings_batch(emb_id_list)
            for i, id_a in enumerate(emb_id_list):
                vec_a = batch_embs.get(id_a)
                if not vec_a:
                    continue
                cands: list[tuple[str, float]] = []
                for j, id_b in enumerate(emb_id_list):
                    if i == j:
                        continue
                    vec_b = batch_embs.get(id_b)
                    if not vec_b:
                        continue
                    sim = cognitive_embedding.cosine_similarity(vec_a, vec_b)
                    if sim >= sim_th:
                        cands.append((id_b, sim))
                cands.sort(key=lambda x: x[1], reverse=True)
                for nb, _sim in cands[:max_neighbors]:
                    adj["similarity"].setdefault(id_a, []).append(
                        (nb, edge_weights.similarity))

    return adj


# ---------------------------------------------------------------
# Adaptive decay (Phase 2.1)
# ---------------------------------------------------------------

def _adaptive_decay(
    multi_adj: dict[str, dict[str, list[tuple[str, float]]]],
    base_decay: float,
) -> float:
    """Adjust decay_factor based on average graph degree."""
    degrees: list[int] = []
    for kind_adj in multi_adj.values():
        for neighbors in kind_adj.values():
            degrees.append(len(neighbors))
    if not degrees:
        return base_decay
    avg_degree = sum(degrees) / len(degrees)
    if avg_degree > 10:
        return 0.4
    elif avg_degree > 5:
        return 0.5
    return max(0.4, base_decay)


# ---------------------------------------------------------------
# Core propagation
# ---------------------------------------------------------------

def propagate(
    seed_ids: list[str],
    multi_adj: dict[str, dict[str, list[tuple[str, float]]]] | None = None,
    *,
    relations_adj: dict[str, set[str]] | None = None,
    similarity_adj: dict[str, list[tuple[str, float]]] | None = None,
    max_hops: int = 3,
    decay_factor: float = 0.6,
    activation_weight: float = 0.3,
    min_activation: float = 0.05,
) -> dict[str, dict]:
    """BFS activation spread from seed nodes.

    v3: accepts multi_adj (new multi-type edge graph) OR legacy
    relations_adj+similarity_adj (old path).

    Returns {node_id: {activation, hops, source_paths, is_seed}}.
    """
    visited: dict[str, list[float]] = {}
    sources: dict[str, list[str]] = {}
    hops: dict[str, int] = {}

    queue: deque[tuple[str, float, int, str]] = deque()
    for sid in seed_ids:
        queue.append((sid, 1.0, 0, sid))

    def _get_neighbors(nid: str) -> list[tuple[str, float]]:
        result: list[tuple[str, float]] = []
        seen: set[str] = set()
        if multi_adj:
            for kind_adj in multi_adj.values():
                for nb, weight in kind_adj.get(nid, []):
                    if nb not in seen:
                        seen.add(nb)
                        result.append((nb, weight))
        else:
            if relations_adj:
                for nb in relations_adj.get(nid, []):
                    if nb not in seen:
                        seen.add(nb)
                        result.append((nb, 1.0))
            if similarity_adj:
                for nb, sim in similarity_adj.get(nid, []):
                    if nb not in seen:
                        seen.add(nb)
                        result.append((nb, max(0.3, min(1.0, sim))))
        return result

    while queue:
        nid, act, hop, src = queue.popleft()
        if nid in visited:
            visited[nid].append(act)
            if src not in sources.get(nid, []):
                sources.setdefault(nid, []).append(src)
            continue
        visited[nid] = [act]
        sources.setdefault(nid, []).append(src)
        hops[nid] = hop
        if hop >= max_hops:
            continue
        next_act = act * decay_factor
        if next_act < min_activation:
            continue
        for nb, edge_weight in _get_neighbors(nid):
            weighted_act = next_act * edge_weight
            if weighted_act >= min_activation:
                queue.append((nb, weighted_act, hop + 1, nid))

    result: dict[str, dict] = {}
    for nid, acts in visited.items():
        stacked = min(1.0, sum(acts))
        if stacked < min_activation and nid not in set(seed_ids):
            continue
        result[nid] = {
            "activation": round(stacked, 4),
            "hops": hops.get(nid, 0),
            "source_paths": sources.get(nid, []),
            "is_seed": nid in set(seed_ids),
        }
    return result


# ---------------------------------------------------------------
# End-to-end entry point
# ---------------------------------------------------------------

async def activate(
    seed_ids: list[str],
    config: dict,
    bucket_mgr: "BucketManager",
    embedding_engine: "EmbeddingEngine | None" = None,
    *,
    cognitive_store: "CognitiveStore | None" = None,
    cognitive_embedding: "CognitiveEmbeddingStore | None" = None,
) -> ActivationResult:
    """Build edge graph then propagate activation from seed nodes.

    v3 dual-path: CognitiveStore (new primary) or BucketManager (old fallback).
    Returns ActivationResult dataclass.
    """
    sa = _sa_cfg(config)
    max_hops = int(sa.get("max_hops", 3))
    decay_factor = float(sa.get("decay_factor", 0.6))
    activation_weight = float(sa.get("activation_weight", 0.3))
    min_activation = float(sa.get("min_activation", 0.05))
    adaptive_enabled = bool(sa.get("adaptive_decay", True))

    result = ActivationResult(
        seeds=list(seed_ids),
        max_hops=max_hops,
        decay_factor=decay_factor,
    )

    if not seed_ids:
        logger.debug("No seed ids provided, skipping propagation")
        return result

    use_new = bool(cognitive_store and cognitive_embedding and cognitive_embedding.enabled)

    if use_new:
        try:
            multi_adj = await _build_multi_edge_graph(
                cognitive_store, cognitive_embedding, config)
        except Exception as e:
            logger.warning("Failed to build multi-edge graph: %s", e)
            return result

        effective_decay = _adaptive_decay(multi_adj, decay_factor) if adaptive_enabled else decay_factor
        result.adaptive_decay = adaptive_enabled
        result.effective_decay = effective_decay

        edge_counts: dict[str, int] = {}
        for kind, kind_adj in multi_adj.items():
            edge_counts[kind] = sum(len(v) for v in kind_adj.values()) // 2
        result.edge_counts = edge_counts

        prop_result = propagate(
            seed_ids, multi_adj=multi_adj,
            max_hops=max_hops, decay_factor=effective_decay,
            activation_weight=activation_weight, min_activation=min_activation,
        )

        result.total_nodes = len(prop_result)
        node_titles: dict[str, str] = {}
        active_ids = list(prop_result.keys())
        if active_ids and cognitive_store:
            for nid in active_ids:
                try:
                    card = await cognitive_store.get_summary(nid)
                    if card:
                        node_titles[nid] = card.title
                except Exception:
                    pass

        result.activated = [
            ActivationNode(
                item_id=nid, item_type="summary",
                title=node_titles.get(nid, nid),
                activation=data["activation"], hops=data.get("hops", 0),
                source_paths=data.get("source_paths", []),
                is_seed=data.get("is_seed", False),
            ) for nid, data in prop_result.items()
        ]
        result.activated.sort(key=lambda x: x.activation, reverse=True)

    else:
        try:
            buckets = await bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            logger.warning("Failed to list buckets for activation graph: %s", e)
            return result
        if not buckets:
            return result

        relations_adj = _edge_graph_by_id(buckets)
        similarity_adj = None
        if embedding_engine and getattr(embedding_engine, "enabled", False):
            sim_adj = await _build_similarity_adj(buckets, embedding_engine, config)
            if sim_adj:
                similarity_adj = sim_adj

        result.effective_decay = decay_factor
        prop_result = propagate(
            seed_ids,
            relations_adj=relations_adj, similarity_adj=similarity_adj,
            max_hops=max_hops, decay_factor=decay_factor,
            activation_weight=activation_weight, min_activation=min_activation,
        )

        result.total_nodes = len(prop_result)
        result.activated = [
            ActivationNode(
                item_id=nid, item_type="bucket", title=nid,
                activation=data["activation"], hops=data.get("hops", 0),
                source_paths=data.get("source_paths", []),
                is_seed=data.get("is_seed", False),
            ) for nid, data in prop_result.items()
        ]

    logger.info(
        "Spreading activation: %d seeds -> %d activated (hops=%d, decay=%.2f)",
        len(seed_ids), result.total_nodes, max_hops, result.effective_decay)
    return result


async def _build_similarity_adj(
    buckets: list[dict],
    embedding_engine: "EmbeddingEngine",
    config: dict,
) -> dict[str, list[tuple[str, float]]]:
    """LEGACY: per-node sorted neighbor list from embedding cosine."""
    thresholds = resolve_network_thresholds(config)
    sim_th = thresholds["similarity_threshold"]
    max_neighbors = int(config.get("network", {}).get("max_neighbors_per_node", 5))

    embeddings: dict[str, list[float]] = {}
    node_ids: list[str] = []
    for b in buckets:
        bid = b.get("id") or b.get("bucket_id", "")
        if not bid:
            continue
        emb = await embedding_engine.get_embedding(bid)
        if emb is not None:
            embeddings[bid] = emb
            node_ids.append(bid)

    if len(node_ids) < 2:
        return {}

    adj: dict[str, list[tuple[float, str]]] = {nid: [] for nid in node_ids}
    for i, id_a in enumerate(node_ids):
        for id_b in node_ids[i + 1:]:
            sim = embedding_engine._cosine_similarity(embeddings[id_a], embeddings[id_b])
            if sim >= sim_th:
                adj[id_a].append((sim, id_b))
                adj[id_b].append((sim, id_a))

    result: dict[str, list[tuple[str, float]]] = {}
    for nid, neighbors in adj.items():
        neighbors.sort(key=lambda x: x[0], reverse=True)
        result[nid] = [(nb, sim) for sim, nb in neighbors[:max_neighbors]]
    return result


# ---------------------------------------------------------------
# Score fusion
# ---------------------------------------------------------------

def merge_scores(
    hits: list[dict],
    activation_map: dict[str, dict] | ActivationResult,
    config: dict,
    *,
    score_field: str = "retrieval_score",
    diversity_rerank: bool = True,
    max_same_category: int = 3,
) -> list[dict]:
    """Fuse base retrieval scores with spreading activation.

    v3: accepts either raw activation_map dict or ActivationResult dataclass.
    Adds diversity re-rank at output (Phase 2.2).
    """
    sa = _sa_cfg(config)
    act_weight = float(sa.get("activation_weight", 0.3))

    if isinstance(activation_map, ActivationResult):
        act_lookup: dict[str, dict] = {}
        for node in activation_map.activated:
            act_lookup[node.item_id] = {
                "activation": node.activation, "hops": node.hops,
                "source_paths": node.source_paths, "is_seed": node.is_seed,
            }
    else:
        act_lookup = activation_map

    for h in hits:
        hid = str(h.get("id") or h.get("item_id") or h.get("bucket_id") or "")
        act_info = act_lookup.get(hid)
        base = float(h.get(score_field) or h.get("score") or 0)
        if act_info:
            h["spreading_activation"] = act_info["activation"]
            h["activation_hops"] = act_info.get("hops", 0)
            h["activation_source"] = act_info.get("source_paths", [])
            h["is_seed"] = act_info.get("is_seed", False)
            h["final_score"] = round(base * (1 + act_info["activation"] * act_weight), 4)
        else:
            h["spreading_activation"] = 0.0
            h["activation_hops"] = 0
            h["activation_source"] = []
            h["is_seed"] = False
            h["final_score"] = round(base, 4)

    hits.sort(key=lambda h: h.get("final_score", 0), reverse=True)

    if diversity_rerank and len(hits) > max_same_category:
        hits = _diversity_rerank(hits, max_same_category)

    return hits


def _diversity_rerank(hits: list[dict], max_same_category: int = 3) -> list[dict]:
    """Phase 2.2: Light reorder so top-k spans multiple categories."""
    reordered: list[dict] = []
    cat_counts: dict[str, int] = {}
    deferred: list[dict] = []

    for h in hits:
        cat = str(h.get("category") or h.get("domain", "") or "")
        if cat_counts.get(cat, 0) < max_same_category:
            reordered.append(h)
            cat_counts[cat] = cat_counts.get(cat, 0) + 1
        else:
            deferred.append(h)

    reordered.extend(deferred)
    return reordered


# ---------------------------------------------------------------
# Cold spots discovery (Phase 3.2)
# ---------------------------------------------------------------

def find_cold_spots(
    activation_result: ActivationResult,
    multi_adj: dict[str, dict[str, list[tuple[str, float]]]],
    *,
    degree_pctile: float = 70,
    activation_max: float = 0.3,
    top_k: int = 5,
) -> list[str]:
    """
    Find structurally important but under-activated nodes.

    'Cold spots' are nodes that have high graph degree (top degree_pctile)
    but received low activation (< activation_max) during spreading.
    These represent "interesting but unexplored" mental territory.

    Returns list of node IDs, sized at most top_k.
    """
    if not multi_adj or not activation_result.activated:
        return []

    # Build degree map from multi_adj
    degrees: dict[str, int] = {}
    for kind_adj in multi_adj.values():
        for nid, neighbors in kind_adj.items():
            degrees[nid] = degrees.get(nid, 0) + len(neighbors)

    if not degrees:
        return []

    # Activation lookup
    act_map: dict[str, float] = {
        node.item_id: node.activation
        for node in activation_result.activated
    }

    # Collect all nodes with their degree and activation
    scored_nodes: list[tuple[str, int, float]] = []
    for nid, deg in degrees.items():
        act = act_map.get(nid, 0.0)
        scored_nodes.append((nid, deg, act))

    if not scored_nodes:
        return []

    # Degree threshold at given percentile
    degs = sorted([d for _, d, _ in scored_nodes])
    idx = min(len(degs) - 1, int(len(degs) * degree_pctile / 100.0))
    degree_threshold = degs[idx] if idx >= 0 else 0

    # Score coldness: high degree + low activation -> high score
    # Normalize both to [0,1], then coldness = (1 - act_norm) * deg_norm
    max_deg = max(degs) if degs else 1
    cold: list[tuple[str, float]] = []
    for nid, deg, act in scored_nodes:
        if deg < degree_threshold:
            continue
        if act > activation_max:
            continue
        deg_norm = deg / max(max_deg, 1)
        act_norm = act / max(activation_max, 0.01)
        cold_score = (1.0 - act_norm) * deg_norm
        cold.append((nid, cold_score))

    cold.sort(key=lambda x: x[1], reverse=True)
    return [nid for nid, _ in cold[:top_k]]
