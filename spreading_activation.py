# ============================================================
# Module: Spreading Activation (spreading_activation.py)
# 模块：扩散激活引擎
#
# Reverie v2: replaces score-sorting with graph-traversal surfacing.
# Seed nodes retrieved by BM25+cosine hybrid spread activation
# along sleep relations + embedding similarity edges via BFS.
# Multi-source activation stacks; decay per hop.
# Reverie v2：用图遍历浮现替代分数排序。BM25+cosine 混合检索
# 得到的种子节点沿 sleep relations + embedding 相似度边做 BFS
# 扩散，多源激活叠加，逐跳衰减。
#
# Edge sources:
#   1. Sleep relations (frontmatter.relations, weight=1.0)
#   2. Embedding similarities (cosine >= threshold, top-k per node)
# 边来源：sleep 写入的 relations + embedding 余弦近邻
# ============================================================

from __future__ import annotations

import logging
from collections import deque
from typing import TYPE_CHECKING, Any

from network_graph import _canonical_pair, resolve_network_thresholds

if TYPE_CHECKING:
    from bucket_manager import BucketManager
    from embedding_engine import EmbeddingEngine

logger = logging.getLogger("vestige.spreading_activation")


# ── Config helpers ──────────────────────────────────────────

def _sa_cfg(config: dict) -> dict:
    return config.get("spreading_activation", {}) or {}


def _edge_graph_by_id(buckets: list[dict]) -> dict[str, set[str]]:
    """
    Build adjacency {node_id: {neighbor_id}} from sleep relations.
    No embedding needed — works offline.
    """
    adj: dict[str, set[str]] = {}
    node_ids: set[str] = {b.get("id", b.get("bucket_id", "")) for b in buckets if b.get("id") or b.get("bucket_id")}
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


# ── Core propagation ────────────────────────────────────────

def propagate(
    seed_ids: list[str],
    relations_adj: dict[str, set[str]] | None,
    similarity_adj: dict[str, list[tuple[str, float]]] | None,
    max_hops: int = 3,
    decay_factor: float = 0.6,
    activation_weight: float = 0.3,
    min_activation: float = 0.05,
) -> dict[str, dict]:
    """
    BFS activation spread from seed nodes.

    Each seed starts with activation = 1.0.
    Activation decays by `decay_factor` per hop.
    Relations edges carry full weight; similarity edges carry weight*cosine.
    If a node is reached via multiple paths, activation values stack (cap 1.0).
    Returns {node_id: {activation, hops, source_paths}}.
    """
    visited: dict[str, list[float]] = {}
    sources: dict[str, list[str]] = {}
    hops: dict[str, int] = {}

    queue: deque[tuple[str, float, int, str]] = deque()
    for sid in seed_ids:
        queue.append((sid, 1.0, 0, sid))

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

        seen_neighbors: set[str] = set()

        # Relations edges (weight 1.0)
        if relations_adj:
            for nb in relations_adj.get(nid, []):
                if nb not in seen_neighbors:
                    seen_neighbors.add(nb)
                    queue.append((nb, next_act, hop + 1, nid))

        # Similarity edges (weight * cosine)
        if similarity_adj:
            for nb, sim in similarity_adj.get(nid, []):
                if nb not in seen_neighbors:
                    seen_neighbors.add(nb)
                    weighted_act = next_act * max(0.3, min(1.0, sim))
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


# ── End-to-end entry point ──────────────────────────────────

async def activate(
    seed_ids: list[str],
    config: dict,
    bucket_mgr: "BucketManager",
    embedding_engine: "EmbeddingEngine | None" = None,
) -> dict[str, dict]:
    """
    Build edge graph from all active memories, then propagate activation
    from seed nodes.  Async because it lists buckets and calls embedding.
    Returns {node_id: {activation, hops, source_paths, is_seed}}.
    """
    sa = _sa_cfg(config)
    max_hops = int(sa.get("max_hops", 3))
    decay_factor = float(sa.get("decay_factor", 0.6))
    activation_weight = float(sa.get("activation_weight", 0.3))
    min_activation = float(sa.get("min_activation", 0.05))

    if not seed_ids:
        logger.debug("No seed ids provided, skipping propagation")
        return {}

    try:
        buckets = await bucket_mgr.list_all(include_archive=False)
    except Exception as e:
        logger.warning(f"Failed to list buckets for activation graph: {e}")
        return {}

    if not buckets:
        return {}

    # ── Relations adjacency ──
    relations_adj = _edge_graph_by_id(buckets)

    # ── Similarity adjacency (embedding) ──
    similarity_adj: dict[str, list[tuple[str, float]]] | None = None
    if embedding_engine and getattr(embedding_engine, "enabled", False):
        sim_adj = await _build_similarity_adj(buckets, embedding_engine, config)
        if sim_adj:
            similarity_adj = sim_adj

    # ── Propagate ──
    result = propagate(
        seed_ids,
        relations_adj,
        similarity_adj,
        max_hops=max_hops,
        decay_factor=decay_factor,
        activation_weight=activation_weight,
        min_activation=min_activation,
    )

    logger.info(
        "Spreading activation propagated from %d seeds → %d activated nodes "
        "(max_hops=%d, decay=%.2f)",
        len(seed_ids), len(result), max_hops, decay_factor,
    )
    return result


async def _build_similarity_adj(
    buckets: list[dict],
    embedding_engine: "EmbeddingEngine",
    config: dict,
) -> dict[str, list[tuple[str, float]]]:
    """Build per-node sorted neighbor list from embedding cosine similarities."""
    thresholds = resolve_network_thresholds(config)
    sim_th = thresholds["similarity_threshold"]
    net_cfg = config.get("network", {}) or {}
    max_neighbors = int(net_cfg.get("max_neighbors_per_node", 5))

    # Collect embeddings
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

    # Prune to top-k per node
    result: dict[str, list[tuple[str, float]]] = {}
    for nid, neighbors in adj.items():
        neighbors.sort(key=lambda x: x[0], reverse=True)
        result[nid] = [(nb, sim) for sim, nb in neighbors[:max_neighbors]]
    return result


# ── Score fusion ────────────────────────────────────────────

def merge_scores(
    hits: list[dict],
    activation_map: dict[str, dict],
    config: dict,
    *,
    score_field: str = "retrieval_score",
) -> list[dict]:
    """
    Fuse base retrieval scores with spreading activation.
    final_score = base_score × (1 + activation × activation_weight)

    Hits without activation keep their original score.
    Returns hits sorted by final_score descending.
    """
    sa = _sa_cfg(config)
    act_weight = float(sa.get("activation_weight", 0.3))

    for h in hits:
        hid = str(h.get("id") or h.get("bucket_id") or "")
        act_info = activation_map.get(hid)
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
    return hits
