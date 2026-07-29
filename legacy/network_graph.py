# ============================================================
# Module: Network Graph Builder (network_graph.py)
# Hybrid edges: embedding cosine (top-k per node) + sleep relations.
# v3: added build_cognitive_network_graph() for SummaryCard model.
# ============================================================

from __future__ import annotations

import glob
import json
import logging
import os
import random
import sqlite3
from typing import Any, TYPE_CHECKING

import frontmatter

from chain_store import ChainStore
from utils import load_config
from wander_types import EdgeTypeWeights, NetworkNode, NetworkEdge

if TYPE_CHECKING:
    from cognitive_store import CognitiveStore
    from cognitive_embedding import CognitiveEmbeddingStore

logger = logging.getLogger("reverie.network")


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


def _load_legacy_relations_map(config: dict) -> dict[str, list[str]]:
    """Relations from archived legacy fragments (v2 migration source)."""
    base = os.path.join(
        config.get("buckets_dir", "buckets"),
        "archive",
        "legacy-fragments",
    )
    if not os.path.isdir(base):
        return {}
    out: dict[str, list[str]] = {}
    for fpath in glob.glob(os.path.join(base, "**", "*.md"), recursive=True):
        try:
            post = frontmatter.load(fpath)
            bid = str((post.metadata or {}).get("id") or "").strip()
            if not bid:
                continue
            rels = [str(r).strip() for r in (post.metadata or {}).get("relations") or [] if str(r).strip()]
            if rels:
                out[bid] = rels
        except Exception as e:
            logger.debug(f"legacy relations skip {fpath}: {e}")
    return out


def load_chain_network_sources(config: dict | None = None) -> tuple[list[dict], list[dict]]:
    """
    Expose v2 dialogue-chain nodes as bucket-shaped records for the network graph.
    Node IDs reuse legacy_bucket_id so existing embeddings + sleep relations stay valid.
    """
    cfg = config or load_config()
    net_cfg = cfg.get("network", {}) or {}
    if not bool(net_cfg.get("include_chain_nodes", True)):
        return [], []

    chains_cfg = cfg.get("chains", {}) or {}
    if not chains_cfg.get("enabled", True):
        return [], []

    cs = ChainStore(cfg)
    relations_map = _load_legacy_relations_map(cfg)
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
                "valence": float(n.get("valence", 0.5)),
                "arousal": float(n.get("arousal", 0.3)),
                "importance": int(n.get("importance", 5)),
                "activation_count": 1,
                "resolved": False,
                "pinned": False,
                "digested": False,
                "relations": relations_map.get(bid, []),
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


async def load_chain_memory_buckets(bucket_mgr, config: dict | None = None) -> list[dict]:
    """
    Chain nodes as list-ready memory records (enriched from legacy archive .md when present).
    Used by /api/memories so v2 migration does not empty the memory card grid.
    """
    cfg = config or load_config()
    chain_buckets, _ = load_chain_network_sources(cfg)
    out: list[dict] = []
    for cb in chain_buckets:
        bid = cb.get("id")
        if not bid:
            continue
        try:
            full = await bucket_mgr.get(bid)
        except Exception:
            full = None
        record = full if full else cb
        meta = dict(record.get("metadata") or {})
        meta["type"] = "chain"
        meta.setdefault("name", cb.get("metadata", {}).get("name"))
        meta.setdefault("domain", cb.get("metadata", {}).get("domain", []))
        meta["chain_id"] = cb.get("metadata", {}).get("chain_id")
        meta["node_index"] = cb.get("metadata", {}).get("node_index")
        record["metadata"] = meta
        out.append(record)
    return out


async def build_network_graph(
    all_buckets: list[dict],
    embedding_engine,
    decay_engine,
    config: dict,
    *,
    extra_sequence_edges: list[dict] | None = None,
) -> dict[str, Any]:
    """
    Build nodes + hybrid edges for /api/network.

    Edge kinds:
      - similarity: embedding 余弦 >= threshold，且为每节点 top-k 强边
      - relation: frontmatter.relations（sleep 写入的跨簇关联）
      - both: 同时满足
    """
    thresholds = resolve_network_thresholds(config)
    net_cfg = config.get("network", {}) or {}
    include_relations = bool(net_cfg.get("include_sleep_relations", True))
    use_embedding_layout = bool(net_cfg.get("use_embedding_layout", True))
    max_neighbors = int(net_cfg.get("max_neighbors_per_node", 5))
    sim_th = thresholds["similarity_threshold"]
    relation_display = thresholds["relation_display_score"]
    relation_boost = thresholds["relation_boost"]

    node_ids: set[str] = {b["id"] for b in all_buckets}
    nodes: list[dict] = []
    embeddings: dict[str, list[float]] = {}
    relation_pairs: set[tuple[str, str]] = set()

    for b in all_buckets:
        meta = b.get("metadata", {}) or {}
        bid = b["id"]
        has_embedding = False
        if embedding_engine:
            try:
                emb = await embedding_engine.get_embedding(bid)
                if emb is not None:
                    embeddings[bid] = emb
                    has_embedding = True
            except Exception:
                pass
        nodes.append({
            "id": bid,
            "name": meta.get("name", bid),
            "type": meta.get("type", "dynamic"),
            "domain": meta.get("domain", []),
            "valence": meta.get("valence", 0.5),
            "arousal": meta.get("arousal", 0.3),
            "score": decay_engine.calculate_score(meta),
            "resolved": meta.get("resolved", False),
            "pinned": meta.get("pinned", False),
            "digested": meta.get("digested", False),
            "has_embedding": has_embedding,
        })

    if include_relations:
        for b in all_buckets:
            bid = b["id"]
            meta = b.get("metadata", {}) or {}
            for rid in meta.get("relations") or []:
                rid = str(rid).strip()
                if rid and rid in node_ids and rid != bid:
                    relation_pairs.add(_canonical_pair(bid, rid))

    similarity_candidates: list[dict] = []
    emb_ids = list(embeddings.keys())
    for i, id_a in enumerate(emb_ids):
        for id_b in emb_ids[i + 1 :]:
            raw_sim = embedding_engine._cosine_similarity(embeddings[id_a], embeddings[id_b])
            if raw_sim < sim_th:
                continue
            key = _canonical_pair(id_a, id_b)
            kind = "both" if key in relation_pairs else "similarity"
            display = raw_sim
            if kind == "both":
                display = min(1.0, raw_sim + relation_boost)
            similarity_candidates.append({
                "source": key[0],
                "target": key[1],
                "similarity": round(display, 3),
                "raw_similarity": round(raw_sim, 3),
                "kind": kind,
            })

    similarity_edges = _prune_top_k_similarity(similarity_candidates, max_neighbors)

    edge_map: dict[tuple[str, str], dict] = {}
    for e in similarity_edges:
        key = _canonical_pair(e["source"], e["target"])
        edge_map[key] = dict(e)

    if include_relations:
        for id_a, id_b in relation_pairs:
            key = _canonical_pair(id_a, id_b)
            if key in edge_map:
                continue
            raw_sim = 0.0
            if id_a in embeddings and id_b in embeddings:
                raw_sim = embedding_engine._cosine_similarity(embeddings[id_a], embeddings[id_b])
            display = min(1.0, max(relation_display, raw_sim))
            edge_map[key] = {
                "source": key[0],
                "target": key[1],
                "similarity": round(display, 3),
                "raw_similarity": round(raw_sim, 3) if raw_sim else None,
                "kind": "relation",
            }

    edges = list(edge_map.values())
    kind_counts: dict[str, int] = {"similarity": 0, "relation": 0, "both": 0, "sequence": 0}
    for e in edges:
        kind_counts[e.get("kind", "similarity")] = kind_counts.get(e.get("kind", "similarity"), 0) + 1

    for e in extra_sequence_edges or []:
        key = _canonical_pair(e["source"], e["target"])
        if key in edge_map:
            continue
        edges.append(dict(e))
        kind_counts["sequence"] = kind_counts.get("sequence", 0) + 1

    layout = _embedding_layout_2d(embeddings) if use_embedding_layout else {}

    chain_node_count = sum(1 for n in nodes if n.get("type") == "chain")

    return {
        "nodes": nodes,
        "edges": edges,
        "layout": layout,
        "meta": {
            **thresholds,
            "include_sleep_relations": include_relations,
            "use_embedding_layout": use_embedding_layout,
            "max_neighbors_per_node": max_neighbors,
            "embedded_node_count": len(embeddings),
            "chain_node_count": chain_node_count,
            "edge_counts": kind_counts,
        },
    }


# ============================================================
# v3: CognitiveStore-based network graph
# ============================================================

async def build_cognitive_network_graph(
    cognitive_store: "CognitiveStore",
    cognitive_embedding: "CognitiveEmbeddingStore | None",
    config: dict,
) -> dict[str, Any]:
    """Build nodes + edges from CognitiveStore SummaryCards.

    Edge kinds: chain_next, segment, source_shared, similarity.
    Returns same {nodes, edges, layout, meta} dict as legacy build_network_graph()
    for API backward compatibility.
    """
    net_cfg = config.get("network", {}) or {}
    use_embedding_layout = bool(net_cfg.get("use_embedding_layout", True))
    max_neighbors = int(net_cfg.get("max_neighbors_per_node", 5))
    thresholds = resolve_network_thresholds(config)
    sim_th = thresholds["similarity_threshold"]
    edge_weights = EdgeTypeWeights.from_config(config.get("spreading_activation", {}))

    # --- Load all summaries ---
    try:
        conn = sqlite3.connect(cognitive_store.summaries.db_path)
        rows = conn.execute(
            "SELECT summary_id, title, category, score, chain_id, segment_group, "
            "prev_card_id, next_card_id, source_event_ids_json, keywords_json "
            "FROM summaries"
        ).fetchall()
        conn.close()
    except Exception as e:
        logger.warning("build_cognitive_network_graph: failed to load summaries: %s", e)
        return {"nodes": [], "edges": [], "layout": {}, "meta": {"error": str(e)}}

    nodes: list[dict] = []
    embeddings: dict[str, list[float]] = {}
    card_ids: set[str] = set()

    for r in rows:
        sid = r[0]
        card_ids.add(sid)
        has_emb = False
        if cognitive_embedding and cognitive_embedding.enabled:
            try:
                emb = await cognitive_embedding.get_embedding(sid)
                if emb:
                    embeddings[sid] = emb
                    has_emb = True
            except Exception:
                pass

        src_ids = _safe_json_list(r[8])
        keywords = _safe_json_list(r[9])

        nodes.append(NetworkNode(
            id=sid, name=r[1] or sid, type="summary",
            category=r[2] or "", score=float(r[3] or 1.0),
            has_embedding=has_emb,
        ).to_dict())

    # --- Build edges ---
    edge_map: dict[tuple[str, str], dict] = {}

    # chain_next edges
    for r in rows:
        sid = r[0]
        for nb in (r[6], r[7]):  # prev_card_id, next_card_id
            if nb and nb in card_ids and nb != sid:
                key = _canonical_pair(sid, nb)
                if key not in edge_map:
                    edge_map[key] = NetworkEdge(
                        source=key[0], target=key[1],
                        similarity=edge_weights.chain_next,
                        kind="chain_next",
                    ).to_dict()

    # segment edges
    by_segment: dict[str, list[str]] = {}
    for r in rows:
        sg = r[5] or ""
        if sg:
            by_segment.setdefault(sg, []).append(r[0])
    for sg, members in by_segment.items():
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                key = _canonical_pair(a, b)
                if key not in edge_map:
                    edge_map[key] = NetworkEdge(
                        source=key[0], target=key[1],
                        similarity=edge_weights.segment,
                        kind="segment",
                    ).to_dict()

    # source_shared edges
    by_source: dict[str, set[str]] = {}
    for r in rows:
        src_ids = _safe_json_list(r[8])
        for evt_id in src_ids:
            by_source.setdefault(evt_id, set()).add(r[0])
    for evt_id, member_set in by_source.items():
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
            raw_sim = cognitive_embedding.cosine_similarity(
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
