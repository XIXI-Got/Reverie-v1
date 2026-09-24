# ============================================================
# Module: Network Graph Builder (network_graph.py)
# Card graph: chain_next + shared-label + embedding cosine (top-k per node).
# v3: build_cognitive_network_graph() over CardStore cards (bucket graph retired).
# ============================================================

from __future__ import annotations

import json
import logging
import random
from typing import Any, TYPE_CHECKING

from chain_store import ChainStore
from utils import load_config
from wander_types import EdgeTypeWeights, NetworkNode, NetworkEdge

if TYPE_CHECKING:
    from card_store import CardStore
    from ember_embedding import EmberEmbeddingStore

logger = logging.getLogger("ember.network")


def resolve_network_thresholds(config: dict) -> dict[str, float]:
    """Derive display thresholds from network + sleep config."""
    net = config.get("network", {}) or {}
    sleep = config.get("sleep", {}) or {}
    cross = float(sleep.get("cross_cluster_threshold", 0.70))
    offset = float(net.get("similarity_threshold_offset", -0.05))
    floor = float(net.get("min_similarity_floor", 0.55))
    explicit = net.get("similarity_threshold")
    if explicit is not None:
        sim_th = float(explicit)
    else:
        sim_th = max(floor, min(0.99, cross + offset))
    relation_boost = float(net.get("relation_boost", 0.08))
    relation_display = min(1.0, cross + relation_boost)
    return {
        "similarity_threshold": sim_th,
        "cross_cluster_threshold": cross,
        "relation_boost": relation_boost,
        "relation_display_score": relation_display,
    }


def _canonical_pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def _embedding_layout_2d(embeddings: dict[str, list[float]]) -> dict[str, dict[str, float]]:
    """
    Cheap 2D projection for initial layout (fixed random projection, reproducible).
    Returns normalized coords in roughly [-1, 1].
    """
    if not embeddings:
        return {}
    rng = random.Random(42)
    sample_id, sample_vec = next(iter(embeddings.items()))
    dim = len(sample_vec)
    if dim < 2:
        return {bid: {"x": 0.0, "y": 0.0} for bid in embeddings}

    wx = [rng.uniform(-1, 1) for _ in range(dim)]
    wy = [rng.uniform(-1, 1) for _ in range(dim)]
    out: dict[str, dict[str, float]] = {}
    xs, ys = [], []
    for bid, vec in embeddings.items():
        if len(vec) != dim:
            continue
        x = sum(a * b for a, b in zip(vec, wx))
        y = sum(a * b for a, b in zip(vec, wy))
        xs.append(x)
        ys.append(y)
        out[bid] = {"x": x, "y": y}

    if not xs:
        return {}
    max_abs = max(max(abs(v) for v in xs), max(abs(v) for v in ys), 1e-6)
    for bid in out:
        out[bid]["x"] = round(out[bid]["x"] / max_abs, 4)
        out[bid]["y"] = round(out[bid]["y"] / max_abs, 4)
    return out


def _prune_top_k_similarity(
    candidates: list[dict],
    max_neighbors: int,
) -> list[dict]:
    """Keep at most max_neighbors similarity edges per node (relations untouched upstream)."""
    if max_neighbors <= 0 or not candidates:
        return candidates

    by_node: dict[str, list[tuple[float, dict]]] = {}
    for e in candidates:
        sim = float(e.get("raw_similarity", e.get("similarity", 0)))
        for nid in (e["source"], e["target"]):
            by_node.setdefault(nid, []).append((sim, e))

    keep: set[tuple[str, str, str]] = set()
    for nid, items in by_node.items():
        items.sort(key=lambda x: x[0], reverse=True)
        seen_edges: set[tuple[str, str]] = set()
        kept = 0
        for sim, e in items:
            key = _canonical_pair(e["source"], e["target"])
            if key in seen_edges:
                continue
            if kept >= max_neighbors:
                break
            seen_edges.add(key)
            keep.add((e["source"], e["target"], e.get("kind", "similarity")))
            kept += 1

    pruned = []
    for e in candidates:
        sig = (e["source"], e["target"], e.get("kind", "similarity"))
        if sig in keep:
            pruned.append(e)
    return pruned


def load_chain_network_sources(config: dict | None = None) -> tuple[list[dict], list[dict]]:
    """
    Expose v2 dialogue-chain nodes as list-shaped records (used by /api/memories
    when include_chain_nodes is on). Node IDs reuse legacy_bucket_id.
    """
    cfg = config or load_config()
    net_cfg = cfg.get("network", {}) or {}
    if not bool(net_cfg.get("include_chain_nodes", True)):
        return [], []

    chains_cfg = cfg.get("chains", {}) or {}
    if not chains_cfg.get("enabled", True):
        return [], []

    cs = ChainStore(cfg)
    buckets: list[dict] = []
    seq_edges: list[dict] = []
    seen_ids: set[str] = set()

    for chain in cs.list_all():
        cid = chain.get("id", "")
        raw_nodes = sorted(chain.get("nodes") or [], key=lambda n: int(n.get("index", 0)))
        prev_id: str | None = None
        for n in raw_nodes:
            bid = str(n.get("legacy_bucket_id") or "").strip()
            if not bid or bid in seen_ids:
                prev_id = bid or prev_id
                continue
            seen_ids.add(bid)
            topics = n.get("topics") or ["未分类"]
            meta = {
                "id": bid,
                "name": n.get("legacy_name") or f"节点{n.get('index', '?')}",
                "type": "chain",
                "domain": topics if isinstance(topics, list) else [str(topics)],
                "importance": int(n.get("importance", 5)),
                "activation_count": 1,
                "relations": [],
                "chain_id": cid,
                "node_index": int(n.get("index", 0)),
                "ref": None,
            }
            buckets.append({
                "id": bid,
                "content": (n.get("content") or "")[:500],
                "metadata": meta,
            })
            if prev_id and prev_id != bid:
                key = _canonical_pair(prev_id, bid)
                seq_edges.append({
                    "source": key[0],
                    "target": key[1],
                    "similarity": 0.92,
                    "raw_similarity": 0.92,
                    "kind": "sequence",
                })
            prev_id = bid

    return buckets, seq_edges


# ============================================================
# v3: EmberStore-based network graph
# ============================================================

async def build_cognitive_network_graph(
    card_store: "CardStore",
    ember_embedding: "EmberEmbeddingStore | None",
    config: dict,
) -> dict[str, Any]:
    """Build nodes + edges from CardStore cards.

    Edge kinds: chain_next, source_shared (topic_labels), similarity.
    (Same-chain clique edges removed — too dense; adjacency kept via chain_next.)
    Returns a {nodes, edges, layout, meta} dict (same envelope the legacy bucket
    graph used, so /api/network consumers are unchanged).
    """
    net_cfg = config.get("network", {}) or {}
    use_embedding_layout = bool(net_cfg.get("use_embedding_layout", True))
    max_neighbors = int(net_cfg.get("max_neighbors_per_node", 5))
    thresholds = resolve_network_thresholds(config)
    sim_th = thresholds["similarity_threshold"]
    edge_weights = EdgeTypeWeights.from_config(config.get("spreading_activation", {}))

    try:
        cards = card_store.list_all()
    except Exception as e:
        logger.warning("build_cognitive_network_graph: failed to load cards: %s", e)
        return {"nodes": [], "edges": [], "layout": {}, "meta": {"error": str(e)}}

    nodes: list[dict] = []
    embeddings: dict[str, list[float]] = {}
    card_ids: set[str] = set()

    # Category names are not useful as shared-label edges (creates giant cliques).
    _skip_shared_labels = {
        "个人记忆", "工作记忆", "技术记忆", "未分类",
        "技术知识", "观点讨论",
    }

    for card in cards:
        sid = card.get("id")
        if not sid:
            continue
        card_ids.add(sid)
        has_emb = False
        if ember_embedding and ember_embedding.enabled:
            try:
                emb = await ember_embedding.get_embedding(sid)
                if emb:
                    embeddings[sid] = emb
                    has_emb = True
            except Exception:
                pass

        nodes.append(NetworkNode(
            id=sid, name=card.get("title") or sid, type="card",
            category=card.get("category") or "",
            score=float(card.get("score", 1.0) or 1.0),
            has_embedding=has_emb,
        ).to_dict())

    # --- Build edges ---
    edge_map: dict[tuple[str, str], dict] = {}

    # chain_next edges (timeline neighbors only — not full same-chain clique)
    for card in cards:
        sid = card.get("id")
        if not sid:
            continue
        for nb in (card.get("prev_card_id"), card.get("next_card_id")):
            if nb and nb in card_ids and nb != sid:
                key = _canonical_pair(sid, nb)
                if key not in edge_map:
                    edge_map[key] = NetworkEdge(
                        source=key[0], target=key[1],
                        similarity=edge_weights.chain_next,
                        kind="chain_next",
                    ).to_dict()

    # source_shared edges (shared topic_labels; skip category-like labels)
    by_label: dict[str, set[str]] = {}
    for card in cards:
        cid = card.get("id")
        if not cid:
            continue
        for label in card.get("topic_labels") or []:
            label_s = str(label).strip()
            if label_s and label_s not in _skip_shared_labels:
                by_label.setdefault(label_s, set()).add(cid)
    for label, member_set in by_label.items():
        members = list(member_set)
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                key = _canonical_pair(a, b)
                if key not in edge_map:
                    edge_map[key] = NetworkEdge(
                        source=key[0], target=key[1],
                        similarity=edge_weights.source_shared,
                        kind="source_shared",
                    ).to_dict()

    # similarity edges (embedding cosine top-k)
    emb_ids = list(embeddings.keys())
    for i, id_a in enumerate(emb_ids):
        for id_b in emb_ids[i + 1:]:
            raw_sim = ember_embedding.cosine_similarity(
                embeddings[id_a], embeddings[id_b])
            if raw_sim < sim_th:
                continue
            key = _canonical_pair(id_a, id_b)
            kind = "similarity"
            if key in edge_map and edge_map[key].get("kind") != "similarity":
                kind = "both"
            edge_map[key] = NetworkEdge(
                source=key[0], target=key[1],
                similarity=round(raw_sim, 3),
                raw_similarity=round(raw_sim, 3),
                kind=kind,
            ).to_dict()

    # Top-k prune similarity edges per node
    sim_only_keys = [k for k, e in edge_map.items() if e.get("kind") in ("similarity", "both")]
    if max_neighbors > 0 and sim_only_keys:
        by_node: dict[str, list[tuple[float, tuple[str, str]]]] = {}
        for key in sim_only_keys:
            e = edge_map[key]
            sim = float(e.get("raw_similarity", e.get("similarity", 0)))
            by_node.setdefault(key[0], []).append((sim, key))
            by_node.setdefault(key[1], []).append((sim, key))
        to_remove: set[tuple[str, str]] = set()
        for nid, items in by_node.items():
            items.sort(key=lambda x: x[0], reverse=True)
            for _, key in items[max_neighbors:]:
                to_remove.add(key)
        for key in to_remove:
            edge_map.pop(key, None)

    edges = list(edge_map.values())
    kind_counts: dict[str, int] = {}
    for e in edges:
        k = e.get("kind", "similarity")
        kind_counts[k] = kind_counts.get(k, 0) + 1

    layout = _embedding_layout_2d(embeddings) if use_embedding_layout else {}

    return {
        "nodes": nodes,
        "edges": edges,
        "layout": layout,
        "meta": {
            **thresholds,
            "include_sleep_relations": False,
            "use_embedding_layout": use_embedding_layout,
            "max_neighbors_per_node": max_neighbors,
            "embedded_node_count": len(embeddings),
            "total_nodes": len(nodes),
            "edge_counts": kind_counts,
            "backend": "cognitive",
        },
    }


def _safe_json_list(raw) -> list:
    if not raw:
        return []
    try:
        val = json.loads(raw) if isinstance(raw, str) else raw
        return val if isinstance(val, list) else []
    except Exception:
        return []
