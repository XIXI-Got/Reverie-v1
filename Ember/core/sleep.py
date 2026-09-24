# ============================================================
# Module: Sleep Engine (sleep.py) -- Phase 4 v3
#
# v3: Time-aware semantic bridge discovery (read-only).
#
# Walks time chains (prev/next card links), discovers semantically similar
# but temporally distant pairs ("bridges"), and reports them without writing
# to any storage. (Legacy bucket clustering removed in cleanup A5.)
# ============================================================

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from wander_types import SleepBridge, SleepBridgeResult

logger = logging.getLogger("ember.sleep")


# ============================================================
# v3: Time-aware semantic bridge discovery
# ============================================================

async def discover_sleep_bridges(
    card_store,
    ember_embedding,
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

    if not ember_embedding or not ember_embedding.enabled:
        result.message = "Embedding engine not enabled"
        return result

    # --- Load all cards with chain metadata ---
    try:
        raw_cards = card_store.list_all()
    except Exception as e:
        logger.warning("discover_sleep_bridges: failed to load cards: %s", e)
        result.message = f"Failed to load cards: {e}"
        return result

    if len(raw_cards) < 2:
        result.message = f"Need at least 2 cards, found {len(raw_cards)}"
        return result

    cards: list[dict] = []
    for card in raw_cards:
        cid = card.get("id")
        if not cid:
            continue
        ts_str = card.get("updated") or card.get("created") or ""
        cards.append({
            "id": cid,
            "title": card.get("title") or "",
            "timestamp": _parse_iso(ts_str),
            "category": card.get("category") or "",
            "keywords": card.get("topic_labels") or [],
            "chain_id": card.get("chain_id") or "",
            "segment_group": card.get("segment_group") or "",
            "prev_card_id": card.get("prev_card_id"),
            "next_card_id": card.get("next_card_id"),
            "score": float(card.get("score", 1.0) or 1.0),
        })

    result.cards_scanned = len(cards)
    card_ids = {c["id"] for c in cards}
    id_to_card = {c["id"]: c for c in cards}

    # --- Get embeddings ---
    embed_ids = await ember_embedding.list_all_ids(item_type="card")
    embed_id_set = {eid for eid, _ in embed_ids}
    emb_card_ids = [cid for cid in card_ids if cid in embed_id_set]
    result.cards_with_embedding = len(emb_card_ids)

    if len(emb_card_ids) < 2:
        result.message = f"Need at least 2 cards with embeddings, found {len(emb_card_ids)}"
        return result

    batch_embs = await ember_embedding.get_embeddings_batch(emb_card_ids)

    # --- Filter for active cards (score > threshold) ---
    active_cards = [c for c in cards if c["id"] in batch_embs and c["score"] > 0.05]

    # If too many cards, sample to control runtime
    import random
    if sample_rate < 1.0 and len(active_cards) > 100:
        k = max(50, int(len(active_cards) * sample_rate))
        active_cards = random.sample(active_cards, k)

    # --- For each card, find top-k similar via embedding search ---
    bridge_candidates: list[dict] = []

    for card in active_cards:
        cid = card["id"]
        vec = batch_embs.get(cid)
        if not vec:
            continue

        excluded: set[str] = {cid}

        if card["prev_card_id"] and card["prev_card_id"] in card_ids:
            excluded.add(card["prev_card_id"])
        if card["next_card_id"] and card["next_card_id"] in card_ids:
            excluded.add(card["next_card_id"])

        sg = card["segment_group"]

        try:
            hits = await ember_embedding.search_by_vector(
                vec,
                top_k=max(top_k * 3, top_k),
                min_cosine=min_cosine,
                item_type="card",
            )
        except Exception as e:
            logger.debug("sleep bridge search failed for %s: %s", cid, e)
            continue

        kept = 0
        for oid, _itype, sim in hits:
            if oid in excluded:
                continue
            other_card = id_to_card.get(oid)
            if not other_card:
                continue
            if sg and other_card["segment_group"] == sg:
                continue
            if oid not in batch_embs:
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
            kept += 1
            if kept >= top_k:
                break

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
# SleepEngine wrapper (API route / MCP tool entry)
# ============================================================

class SleepEngine:
    """
    Thin wrapper over discover_sleep_bridges() for the /api/sleep route
    and the MCP sleep tool. Read-only: never writes to any store.
    """

    def __init__(self, config: dict, *, card_store=None, ember_embedding=None):
        self.config = config or {}
        self.card_store = card_store
        self.ember_embedding = ember_embedding
        self.s_cfg: dict[str, Any] = self.config.get("sleep", {}) or {}

    async def run_sleep(self, dry_run: bool = False) -> str:
        """Time-aware semantic bridge discovery over cards (dry_run is a no-op: zero writes)."""
        del dry_run
        if not self.card_store:
            return "Sleep: card store unavailable."
        if not (self.ember_embedding and getattr(self.ember_embedding, "enabled", False)):
            return "Sleep: card embeddings disabled (embedding.enabled=false); nothing to bridge."
        try:
            result = await discover_sleep_bridges(
                self.card_store, self.ember_embedding, self.config,
            )
            return result.message
        except Exception as e:
            logger.warning("discover_sleep_bridges failed: %s", e)
            return f"Sleep: bridge discovery failed ({e})"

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
