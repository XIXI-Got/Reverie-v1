# ============================================================
# Module: Sleep Engine (sleep.py) -- Phase 4 v3
#
# v3: Time-aware semantic bridge discovery (read-only).
#     Old clustering + cross-cluster writing is deprecated.
#
# New model: walks time chains (prev/next card links), discovers
# semantically similar but temporally distant pairs ("bridges"),
# and reports them without writing to any storage.
#
# Old SleepEngine class preserved for backward compatibility
# with existing API routes and MCP tools.
# ============================================================

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any
from collections import defaultdict

import numpy as np
import sqlite3

from utils import is_news_domain
from wander_types import SleepBridge, SleepBridgeResult

logger = logging.getLogger("reverie.sleep")


# ============================================================
# v3: Time-aware semantic bridge discovery
# ============================================================

async def discover_sleep_bridges(
    cognitive_store,
    cognitive_embedding,
    config: dict,
    *,
    min_cosine: float = 0.55,
    top_k: int = 5,
    max_bridges: int = 20,
    sample_rate: float = 1.0,
) -> SleepBridgeResult:
    """
    Walk time chains through prev/next card links, find semantically
    similar but temporally distant card pairs.

    Filter exclusions:
      - Direct prev/next neighbors (already linked in time chain)
      - Same segment_group (already confirmed related by topic_slicer)

    Returns SleepBridgeResult (zero writes).
    """
    s_cfg = config.get("sleep", {}) or {}
    min_cosine = min_cosine or float(s_cfg.get("cross_cluster_threshold", 0.70))
    max_bridges = max_bridges or int(s_cfg.get("max_connections_per_run", 20))

    result = SleepBridgeResult(
        min_cosine=min_cosine,
        max_bridges=max_bridges,
        dry_run=True,   # v3: always read-only
    )

    if not cognitive_embedding or not cognitive_embedding.enabled:
        result.message = "Embedding engine not enabled"
        return result

    # --- Load all summary cards with chain metadata ---
    try:
        conn = sqlite3.connect(cognitive_store.summaries.db_path)
        rows = conn.execute(
            "SELECT summary_id, title, timestamp, category, keywords_json, "
            "chain_id, segment_group, prev_card_id, next_card_id, score "
            "FROM summaries ORDER BY timestamp ASC"
        ).fetchall()
        conn.close()
    except Exception as e:
        logger.warning("discover_sleep_bridges: failed to load summaries: %s", e)
        result.message = f"Failed to load summaries: {e}"
        return result

    if len(rows) < 2:
        result.message = f"Need at least 2 cards, found {len(rows)}"
        return result

    import json

    cards: list[dict] = []
    for r in rows:
        cards.append({
            "id": r[0], "title": r[1] or "",
            "timestamp": _parse_iso(r[2]),
            "category": r[3] or "",
            "keywords": _safe_json(r[4]),
            "chain_id": r[5] or "",
            "segment_group": r[6] or "",
            "prev_card_id": r[7],
            "next_card_id": r[8],
            "score": float(r[9] or 1.0),
        })

    result.cards_scanned = len(cards)
    card_ids = {c["id"] for c in cards}
    id_to_card = {c["id"]: c for c in cards}

    # --- Get embeddings ---
    embed_ids = await cognitive_embedding.list_all_ids(item_type="summary")
    embed_id_set = {eid for eid, _ in embed_ids}
    emb_card_ids = [cid for cid in card_ids if cid in embed_id_set]
    result.cards_with_embedding = len(emb_card_ids)

    if len(emb_card_ids) < 2:
        result.message = f"Need at least 2 cards with embeddings, found {len(emb_card_ids)}"
        return result

    batch_embs = await cognitive_embedding.get_embeddings_batch(emb_card_ids)

    # --- Filter for active cards (score > threshold) ---
    active_cards = [c for c in cards if c["id"] in batch_embs and c["score"] > 0.05]

    # If too many cards, sample to control runtime
    import random
    if sample_rate < 1.0 and len(active_cards) > 100:
        k = max(50, int(len(active_cards) * sample_rate))
        active_cards = random.sample(active_cards, k)

    # --- For each card, find top-k similar via embedding ---
    bridge_candidates: list[dict] = []

    for card in active_cards:
        cid = card["id"]
        vec = batch_embs.get(cid)
        if not vec:
            continue

        # Build exclusion set for this card
        excluded: set[str] = {cid}  # self

        # Exclude prev/next chain neighbors
        if card["prev_card_id"] and card["prev_card_id"] in card_ids:
            excluded.add(card["prev_card_id"])
        if card["next_card_id"] and card["next_card_id"] in card_ids:
            excluded.add(card["next_card_id"])

        # Exclude same segment_group
        sg = card["segment_group"]

        # Find similar cards
        sim_candidates: list[tuple[str, float]] = []
        for other in active_cards:
            oid = other["id"]
            if oid in excluded:
                continue
            # Exclude same segment_group
            if sg and other["segment_group"] == sg:
                continue
            ovec = batch_embs.get(oid)
            if not ovec:
                continue
            sim = cognitive_embedding.cosine_similarity(vec, ovec)
            if sim >= min_cosine:
                sim_candidates.append((oid, sim))

        # Keep top-k per card
        sim_candidates.sort(key=lambda x: x[1], reverse=True)
        for oid, sim in sim_candidates[:top_k]:
            other_card = id_to_card.get(oid)
            if not other_card:
                continue

            time_gap = 0.0
            if card["timestamp"] and other_card["timestamp"]:
                time_gap = abs(
                    (card["timestamp"] - other_card["timestamp"]).total_seconds()
                ) / 86400.0

            shared_kw = [
                kw for kw in card["keywords"]
                if kw in other_card.get("keywords", [])
            ]

            bridge_candidates.append({
                "card_a": cid, "card_b": oid,
                "card_a_title": card["title"],
                "card_b_title": other_card["title"],
                "similarity": sim,
                "time_gap_days": time_gap,
                "shared_keywords": shared_kw,
            })

    # Deduplicate: keep max similarity per (a,b) pair
    bridge_map: dict[tuple[str, str], dict] = {}
    for b in bridge_candidates:
        key = (b["card_a"], b["card_b"]) if b["card_a"] < b["card_b"] else (b["card_b"], b["card_a"])
        if key not in bridge_map or b["similarity"] > bridge_map[key]["similarity"]:
            bridge_map[key] = b

    # Sort by similarity descending, take top N
    sorted_bridges = sorted(bridge_map.values(), key=lambda x: x["similarity"], reverse=True)
    result.bridges = [
        SleepBridge(
            card_a_id=b["card_a"], card_b_id=b["card_b"],
            card_a_title=b["card_a_title"], card_b_title=b["card_b_title"],
            similarity=b["similarity"], time_gap_days=b["time_gap_days"],
            shared_keywords=b["shared_keywords"],
        ) for b in sorted_bridges[:max_bridges]
    ]
    result.total_bridges = len(result.bridges)

    time_gaps = [b.time_gap_days for b in result.bridges if b.time_gap_days > 0]
    avg_gap = sum(time_gaps) / len(time_gaps) if time_gaps else 0.0
    result.message = (
        f"Discovered {result.total_bridges} semantic bridges across "
        f"{result.cards_scanned} cards ({result.cards_with_embedding} with embeddings). "
        f"Average time gap: {avg_gap:.1f} days."
    )

    return result


# ============================================================
# Legacy SleepEngine (preserved for backward compat)
# ============================================================

class SleepEngine:
    """
    Phase 5: Background memory consolidation via vector clustering.
    (Legacy / deprecated in v3 -- kept for backward API compatibility.)

    v3 note: The old clustering + cross-cluster write approach is superseded
    by discover_sleep_bridges() which is time-aware and read-only.
    This class forwards to the new engine when cognitive_store is available.
    """

    def __init__(self, config: dict, bucket_mgr=None, embedding_engine=None,
                 *, cognitive_store=None, cognitive_embedding=None):
        self.config = config or {}
        self.bucket_mgr = bucket_mgr
        self.embedding_engine = embedding_engine
        self.cognitive_store = cognitive_store
        self.cognitive_embedding = cognitive_embedding
        self.s_cfg: dict[str, Any] = self.config.get("sleep", {}) or {}

    # --- Legacy cosine helpers (keep for backward compat) ---
    @staticmethod
    def _cosine(a: np.ndarray, b: np.ndarray) -> float:
        na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
        if na < 1e-12 or nb < 1e-12:
            return 0.0
        return float(np.dot(a, b) / (na * nb))

    @staticmethod
    def _pairwise_cosine_sim(vecs_list: list[np.ndarray]) -> np.ndarray:
        if not vecs_list:
            return np.zeros((0, 0))
        mat = np.stack(vecs_list, axis=0)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms = np.maximum(norms, 1e-12)
        mat_norm = mat / norms
        return mat_norm @ mat_norm.T

    # --- Legacy cluster_memories ---
    async def cluster_memories(self) -> list[list[str]]:
        if not self.embedding_engine or not self.embedding_engine.enabled:
            return []
        cluster_threshold = float(self.s_cfg.get("cluster_threshold", 0.75))
        min_cluster_size = int(self.s_cfg.get("min_cluster_size", 2))
        try:
            conn = sqlite3.connect(self.embedding_engine.db_path)
            emb_rows = conn.execute("SELECT bucket_id, embedding FROM embeddings").fetchall()
            conn.close()
        except Exception as e:
            logger.warning("Failed to read embeddings.db for sleep clustering: %s", e)
            return []
        if not emb_rows:
            return []
        try:
            all_buckets = await self.bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            logger.warning("list_all failed in cluster_memories: %s", e)
            return []
        meta_map = {b["id"]: b.get("metadata", {}) or {} for b in all_buckets}
        valid_ids: list[str] = []
        vecs: dict[str, np.ndarray] = {}
        import json
        for bid, emb_json in emb_rows:
            m = meta_map.get(bid, {})
            if m.get("resolved", False):
                continue
            btype = m.get("type", "")
            if btype == "feel":
                continue
            if btype == "chunk" and int(m.get("chunk_index", 0)) != 0:
                continue
            if is_news_domain(m):
                continue
            try:
                v = np.asarray(json.loads(emb_json), dtype=float)
                if len(v) > 0:
                    vecs[bid] = v
                    valid_ids.append(bid)
            except Exception:
                continue
        n = len(valid_ids)
        if n < 2:
            return []
        parent = {bid: bid for bid in valid_ids}
        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        def union(x, y):
            px, py = find(x), find(y)
            if px != py:
                parent[px] = py
        sim = self._pairwise_cosine_sim([vecs[bid] for bid in valid_ids])
        i_idx, j_idx = np.where(np.triu(sim, k=1) >= cluster_threshold)
        for i, j in zip(i_idx, j_idx):
            union(valid_ids[i], valid_ids[j])
        groups: dict[str, list[str]] = defaultdict(list)
        for bid in valid_ids:
            groups[find(bid)].append(bid)
        clusters = [g for g in groups.values() if len(g) >= min_cluster_size]
        clusters.sort(key=len, reverse=True)
        return clusters

    async def find_new_connections(self, clusters: list[list[str]]) -> list[tuple[str, str]]:
        if not clusters or len(clusters) < 2:
            return []
        cross_threshold = float(self.s_cfg.get("cross_cluster_threshold", 0.70))
        id_to_cluster: dict[str, int] = {}
        for ci, cl in enumerate(clusters):
            for bid in cl:
                id_to_cluster[bid] = ci
        all_ids = [bid for cl in clusters for bid in cl]
        vecs: dict[str, np.ndarray] = {}
        for bid in all_ids:
            try:
                v = await self.embedding_engine.get_embedding(bid)
                if v:
                    vecs[bid] = np.asarray(v, dtype=float)
            except Exception:
                continue
        ids_with_vecs = [bid for bid in all_ids if bid in vecs]
        if len(ids_with_vecs) < 2:
            return []
        sim = self._pairwise_cosine_sim([vecs[bid] for bid in ids_with_vecs])
        cluster_arr = np.array([id_to_cluster[bid] for bid in ids_with_vecs])
        cross_mask = cluster_arr[:, np.newaxis] != cluster_arr[np.newaxis, :]
        triu_mask = np.triu(np.ones(sim.shape, dtype=bool), k=1)
        hit_i, hit_j = np.where(triu_mask & cross_mask & (sim >= cross_threshold))
        pairs: list[tuple[str, str]] = []
        for i, j in zip(hit_i, hit_j):
            a, b = ids_with_vecs[i], ids_with_vecs[j]
            pairs.append((min(a, b), max(a, b)))
        return list(dict.fromkeys(pairs))

    async def write_connections(self, pairs: list[tuple[str, str]], dry_run: bool = False) -> int:
        if not pairs:
            return 0
        max_conn = int(self.s_cfg.get("max_connections_per_run", 20))
        limited = pairs[:max_conn]
        if dry_run:
            return min(len(limited) * 2, max_conn * 2)
        written = 0
        for a, b in limited:
            ok1 = await self.bucket_mgr.append_relations(a, [b])
            ok2 = await self.bucket_mgr.append_relations(b, [a])
            if ok1:
                written += 1
            if ok2:
                written += 1
        return written

    # --- run_sleep: v3 routes to new engine if available ---

    async def run_sleep(self, dry_run: bool = False) -> str:
        """
        v3: Prefers time-aware semantic bridge discovery when
        cognitive_store + cognitive_embedding are available.
        Falls back to legacy clustering + cross-cluster for old storage.
        """
        # v3 new path
        if self.cognitive_store and self.cognitive_embedding and self.cognitive_embedding.enabled:
            try:
                result = await discover_sleep_bridges(
                    self.cognitive_store, self.cognitive_embedding, self.config,
                )
                return result.message
            except Exception as e:
                logger.warning("discover_sleep_bridges failed, falling back to legacy: %s", e)

        # Legacy path
        try:
            clusters = await self.cluster_memories()
            if not clusters:
                return "Sleep: not enough clusterable memories (need >= 2 valid embeddings meeting filters)."
            cross_pairs = await self.find_new_connections(clusters)
            newly_written = await self.write_connections(cross_pairs, dry_run=dry_run)
            cluster_sizes = [len(c) for c in clusters]
            summary = [
                "=== Sleep Mode (Phase 5 memory consolidation) ===",
                f"Found {len(clusters)} clusters (sizes: {cluster_sizes})",
                f"Cross-cluster candidates: {len(cross_pairs)}",
            ]
            if dry_run:
                summary.append(f"[dry_run] Would write {newly_written} new relations")
            else:
                summary.append(f"Wrote {newly_written} new relations (idempotent)")
            summary.append("Tip: these are 'surprising but related' connections, surfaced in next breath/dream.")
            return "\n".join(summary)
        except Exception as e:
            logger.warning("run_sleep encountered unexpected error: %s", e)
            return ""


# ---------------------------------------------------------
# Background scheduler (api.py lifespan)
# ---------------------------------------------------------
async def run_sleep_in_executor(sleep_engine, dry_run: bool = False) -> str:
    import asyncio as _asyncio
    loop = _asyncio.get_running_loop()
    def _worker():
        worker_loop = _asyncio.new_event_loop()
        try:
            _asyncio.set_event_loop(worker_loop)
            return worker_loop.run_until_complete(sleep_engine.run_sleep(dry_run=dry_run))
        finally:
            worker_loop.close()
    return await loop.run_in_executor(None, _worker)


class SleepScheduler:
    """Periodic background sleep runs."""

    def __init__(self, config: dict, sleep_engine: SleepEngine | None):
        s_cfg = config.get("sleep", {}) or {}
        self.sleep_engine = sleep_engine
        self.enabled = bool(s_cfg.get("auto_run", False)) and sleep_engine is not None
        self.interval_hours = float(s_cfg.get("check_interval_hours", 24))
        self.dry_run = bool(s_cfg.get("scheduled_dry_run", False))
        self.run_on_startup = bool(s_cfg.get("run_on_startup", True))
        self.startup_delay_seconds = float(s_cfg.get("startup_delay_seconds", 90))
        self._running = False
        self._task: asyncio.Task | None = None

    @property
    def is_running(self) -> bool:
        return self._running

    async def ensure_started(self) -> None:
        if self.enabled and not self._running:
            await self.start()

    async def start(self) -> None:
        if self._running or not self.enabled:
            return
        self._running = True
        self._task = asyncio.create_task(self._background_loop())
        logger.info("Sleep scheduler started, interval: %sh, dry_run=%s", self.interval_hours, self.dry_run)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Sleep scheduler stopped")

    async def _background_loop(self) -> None:
        if self.run_on_startup:
            try:
                await asyncio.sleep(self.startup_delay_seconds)
                if not self._running:
                    return
                result = await run_sleep_in_executor(self.sleep_engine, self.dry_run)
                logger.info("Startup sleep cycle: %s", (result or "")[:300])
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.warning("Startup sleep cycle failed: %s", e)
        while self._running:
            try:
                await asyncio.sleep(self.interval_hours * 3600)
            except asyncio.CancelledError:
                break
            if not self._running:
                break
            try:
                result = await run_sleep_in_executor(self.sleep_engine, self.dry_run)
                logger.info("Scheduled sleep cycle: %s", (result or "")[:300])
            except Exception as e:
                logger.warning("Scheduled sleep cycle failed: %s", e)


# --- helpers ---

def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _safe_json(raw) -> list:
    if not raw:
        return []
    try:
        import json
        val = json.loads(raw) if isinstance(raw, str) else raw
        return val if isinstance(val, list) else []
    except Exception:
        return []
