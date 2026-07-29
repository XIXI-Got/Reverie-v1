# ============================================================
# Module: Topic Mixer (topic_mixer.py) -- Phase 4
#
# Randomly samples "idle but interesting" memories, mixes their embeddings
# via softmax(interest) + optional Gaussian noise into a synthetic unit vector,
# then uses it for cosine retrieval.
#
# v2: dual-path data source -- CognitiveStore (new) with BucketManager fallback (old).
#     Returns WanderResult dataclass for unified API+MCP consumption.
# ============================================================

from __future__ import annotations

import os
import random
import sqlite3
import logging
from datetime import datetime
from typing import Any, TYPE_CHECKING

import numpy as np

from bucket_manager import BucketManager
from embedding_engine import EmbeddingEngine
from wander_types import WanderResult, WanderSeed, WanderHit

if TYPE_CHECKING:
    from cognitive_store import CognitiveStore
    from cognitive_embedding import CognitiveEmbeddingStore

logger = logging.getLogger("reverie.topic_mixer")


def _parse_iso_stamp(ts_str: str) -> datetime | None:
    """Robust ISO timestamp parse. Returns None on failure."""
    if not ts_str:
        return None
    try:
        s = str(ts_str).replace("Z", "+00:00")
        return datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None


def _days_since(dt: datetime | None) -> float:
    """Days since given datetime, or large number if None."""
    if dt is None:
        return 999.0
    return max(0.0, (datetime.now() - dt).total_seconds() / 86400.0)


class TopicMixer:
    """
    Phase 4: Vector-based random topic mixing / wandering.

    v2: supports dual data source path.
      - cognitive_store + cognitive_embedding (new, primary)
      - bucket_mgr + embedding_engine (old, deprecated fallback)
    """

    def __init__(
        self,
        config: dict,
        bucket_mgr: BucketManager,
        embedding_engine: EmbeddingEngine,
        *,
        cognitive_store: "CognitiveStore | None" = None,
        cognitive_embedding: "CognitiveEmbeddingStore | None" = None,
    ):
        self.config = config or {}
        self.bucket_mgr = bucket_mgr
        self.embedding_engine = embedding_engine
        self.cognitive_store = cognitive_store
        self.cognitive_embedding = cognitive_embedding
        self.w_cfg: dict[str, Any] = self.config.get("wander", {}) or {}

        # --- Tabu list (Phase 2.5): (item_id, rounds_left) ---
        self._tabu: list[tuple[str, int]] = []
        self._tabu_max_size: int = 50
        self._tabu_decay_rounds: int = 10

    # ---------------------------------------------------------
    # Tabu management (Phase 2.5)
    # ---------------------------------------------------------

    def _tabu_contains(self, item_id: str) -> bool:
        return any(t[0] == item_id for t in self._tabu)

    def _tabu_add(self, item_ids: list[str]) -> None:
        for sid in item_ids:
            self._tabu.append((sid, self._tabu_decay_rounds))
        if len(self._tabu) > self._tabu_max_size:
            self._tabu = self._tabu[-self._tabu_max_size:]

    def _tabu_decay(self) -> None:
        self._tabu = [(sid, r - 1) for sid, r in self._tabu if r > 1]

    # ---------------------------------------------------------
    # Candidate selection
    # ---------------------------------------------------------

    async def get_wander_candidates(
        self,
        strategy: str = "random",
        context_query: str | None = None,
        context_keywords: list[str] | None = None,
    ) -> list[dict]:
        """
        Select eligible candidates for wander mixing.

        v2 dual-path:
          Primary: CognitiveStore.summaries (new storage)
          Fallback: BucketManager.list_all (old storage)

        Candidates must have:
          - custom_scores.interest >= wander.min_interest
          - idle >= wander.min_idle_days (last_active > timestamp fallback)
          - embedding in the respective vector store

        strategy: "random" | "context_biased" | "diversity" (Phase 2 expansions)
        Returns: [{"id": str, "interest": float, "title": str, "category": str,
                    "item_type": str, "days_idle": float}, ...]
        """
        min_interest = float(self.w_cfg.get("min_interest", 0.3))
        min_idle_days = float(self.w_cfg.get("min_idle_days", 3))
        sample_size = int(self.w_cfg.get("sample_size", 5))

        # --- New path: use CognitiveStore + CognitiveEmbedding ---
        if self.cognitive_store and self.cognitive_embedding and self.cognitive_embedding.enabled:
            return await self._get_candidates_new(
                min_interest, min_idle_days, sample_size,
                strategy=strategy,
                context_query=context_query,
                context_keywords=context_keywords,
            )

        # --- Old path: use BucketManager + EmbeddingEngine (fallback) ---
        return await self._get_candidates_old(min_interest, min_idle_days, sample_size)

    async def _get_candidates_new(
        self,
        min_interest: float,
        min_idle_days: float,
        sample_size: int,
        *,
        strategy: str = "random",
        context_query: str | None = None,
        context_keywords: list[str] | None = None,
    ) -> list[dict]:
        """New path: CognitiveStore summaries with cognitive_embeddings."""
        try:
            embed_ids = await self.cognitive_embedding.list_all_ids(item_type="summary")
            embed_id_set = {eid for eid, etype in embed_ids}
        except Exception as e:
            logger.warning(f"Failed to read cognitive_embeddings for wander: {e}")
            return []

        if not embed_id_set:
            return []

        # Load all summaries via a broad query. In production this should be
        # paginated; for typical memory counts (<10k) a full scan is acceptable.
        try:
            all_cards = await self.cognitive_store.summaries.list_by_category(
                user_id="",    # empty = all users, filter in-code
                category=None,  # will skip this filter
                limit=5000,
            )
            # Re-query without category filter workaround: direct SQL
            import sqlite3 as _sq
            conn = _sq.connect(self.cognitive_store.summaries.db_path)
            rows = conn.execute(
                "SELECT summary_id, title, category, timestamp, importance, "
                "keywords_json, custom_scores_json, score "
                "FROM summaries ORDER BY score DESC LIMIT 5000"
            ).fetchall()
            conn.close()

            from types import SummaryCard
            cards = []
            for r in rows:
                card = SummaryCard(
                    id=r[0], title=r[1], category=r[2],
                    timestamp=_parse_iso_stamp(r[3]) or datetime.now(),
                    importance=float(r[4]),
                    keywords=_safe_json_list(r[5]),
                    custom_scores=_safe_json_dict(r[6]),
                    score=float(r[7]),
                )
                cards.append(card)
        except Exception as e:
            logger.warning(f"Failed to list summaries for wander: {e}")
            return []

        candidates: list[dict] = []
        now = datetime.now()

        for card in cards:
            if card.id not in embed_id_set:
                continue

            # Interest filter (v2: custom_scores.interest restored as annotation slot)
            cs = card.custom_scores or {}
            try:
                interest = float(cs.get("interest", 0.5))
            except (TypeError, ValueError):
                interest = 0.5
            if interest < min_interest:
                continue

            # Idle filter: last_active > timestamp fallback
            days_idle = _days_since(card.timestamp)
            if days_idle < min_idle_days:
                continue

            # Score threshold: skip near-expired cards
            if card.score < 0.05:
                continue

            candidates.append({
                "id": card.id,
                "item_type": "summary",
                "interest": interest,
                "title": card.title,
                "category": card.category,
                "days_idle": days_idle,
            })

        if not candidates:
            return []

        # Phase 2.6: diversity-aware sampling via category distribution
        if strategy == "diversity" and len(candidates) >= 3:
            return self._sample_diversity(candidates, sample_size)

        # Phase 2.7: context-biased sampling
        if strategy == "context_biased" and context_keywords:
            return self._sample_context_biased(candidates, sample_size, context_keywords)

        # Default: random sampling with tabu soft exclusion
        candidates = self._apply_tabu_soft(candidates)
        k = min(sample_size, len(candidates))
        try:
            return random.sample(candidates, k)
        except ValueError:
            return candidates[:k]

    async def _get_candidates_old(
        self, min_interest: float, min_idle_days: float, sample_size: int,
    ) -> list[dict]:
        """Old path: BucketManager + EmbeddingEngine. Preserved for backward compat."""
        if not self.embedding_engine or not self.embedding_engine.enabled:
            return []

        try:
            conn = sqlite3.connect(self.embedding_engine.db_path)
            emb_rows = conn.execute("SELECT bucket_id FROM embeddings").fetchall()
            conn.close()
            emb_ids = {r[0] for r in emb_rows}
        except Exception as e:
            logger.warning(f"Failed to read embeddings.db for wander candidates: {e}")
            return []

        if not emb_ids:
            return []

        try:
            all_buckets = await self.bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            logger.warning(f"list_all failed in get_wander_candidates: {e}")
            return []

        candidates: list[dict] = []
        now = datetime.now()

        for b in all_buckets:
            bid = b.get("id")
            if bid not in emb_ids:
                continue

            meta = b.get("metadata", {}) or {}
            if meta.get("resolved", False):
                continue
            btype = meta.get("type", "")
            if btype in ("feel", "permanent"):
                continue
            if btype == "chunk" and int(meta.get("chunk_index", 0)) != 0:
                continue

            cs = meta.get("custom_scores", {}) or {}
            try:
                interest = float(cs.get("interest", 0.5))
            except (TypeError, ValueError):
                interest = 0.5
            if interest < min_interest:
                continue

            last_str = meta.get("last_active", meta.get("created", ""))
            last_dt = _parse_iso_stamp(str(last_str))
            days_idle = _days_since(last_dt)
            if days_idle < min_idle_days:
                continue

            candidates.append({
                "id": bid,
                "item_type": "bucket",
                "interest": interest,
                "title": meta.get("name", bid),
                "category": "",
                "days_idle": days_idle,
            })

        if not candidates:
            return []

        k = min(sample_size, len(candidates))
        try:
            return random.sample(candidates, k)
        except ValueError:
            return candidates[:k]

    # ---------------------------------------------------------
    # Sampling strategies (Phase 2.6, 2.7)
    # ---------------------------------------------------------

    def _apply_tabu_soft(self, candidates: list[dict]) -> list[dict]:
        """Soft-exclude tabu ids. If enough remain, remove tabu; else keep all."""
        non_tabu = [c for c in candidates if not self._tabu_contains(c["id"])]
        return non_tabu if len(non_tabu) >= 2 else candidates

    def _sample_diversity(self, candidates: list[dict], sample_size: int) -> list[dict]:
        """Ensure sampled candidates span multiple categories when possible."""
        by_cat: dict[str, list[dict]] = {}
        for c in candidates:
            cat = c.get("category", "unknown")
            by_cat.setdefault(cat, []).append(c)

        sampled: list[dict] = []
        cats = list(by_cat.keys())
        random.shuffle(cats)

        # Round-robin from each category until we have enough
        idx = 0
        while len(sampled) < sample_size and any(by_cat.values()):
            cat = cats[idx % len(cats)]
            pool = by_cat.get(cat, [])
            if pool:
                pick = pool.pop(random.randrange(len(pool)))
                # Avoid tabs if possible
                pick = self._apply_tabu_soft([pick]) if self._tabu_contains(pick["id"]) else [pick]
                sampled.extend(pick[:1])
                if not pool:
                    by_cat.pop(cat, None)
            idx += 1

        if len(sampled) < sample_size:
            # Fill remainder randomly
            remaining = [c for pool in by_cat.values() for c in pool]
            remaining = self._apply_tabu_soft(remaining)
            try:
                sampled.extend(random.sample(remaining, sample_size - len(sampled)))
            except ValueError:
                sampled.extend(remaining[:sample_size - len(sampled)])

        return sampled[:sample_size]

    def _sample_context_biased(
        self, candidates: list[dict], sample_size: int, context_keywords: list[str],
    ) -> list[dict]:
        """Weight candidates by keyword overlap with current context."""
        if not context_keywords:
            return self._apply_tabu_soft(candidates)[:sample_size]

        kw_set = set(k.lower() for k in context_keywords)
        scored: list[tuple[dict, float]] = []
        for c in candidates:
            # Try to get keywords from the candidate. Since we don't have
            # per-card keyword access here, fall back to category match.
            cat_match = 1.5 if c.get("category", "").lower() in kw_set else 0.0
            title_match = sum(
                1.0 for kw in kw_set if kw in c.get("title", "").lower()
            )
            score = 1.0 + cat_match + title_match * 0.5
            scored.append((c, score))

        scored.sort(key=lambda x: x[1], reverse=True)
        # Weighted random: top 2x sample_size get sampled
        pool = self._apply_tabu_soft([c for c, _ in scored[:sample_size * 2]])
        k = min(sample_size, len(pool))
        try:
            return random.sample(pool, k)
        except ValueError:
            return pool[:k]

    # ---------------------------------------------------------
    # Embedding mixing
    # ---------------------------------------------------------

    async def mix_embeddings(
        self, candidates: list[dict], force_noise: bool = False
    ) -> list[float] | None:
        """
        Convex combination of candidate embeddings:
          weights = softmax(interest scores) + optional N(0, noise_sigma)
          noise from config wander.noise_sigma (default 0.01)
          force_noise=True enforces noise even if sigma=0 (uses 0.05)
        Returns L2-normalized synthetic vector (list[float]), or None on failure.
        """
        if not candidates:
            return None

        # Determine which embedding store to use
        use_new = bool(self.cognitive_embedding and self.cognitive_embedding.enabled)
        use_old = bool(self.embedding_engine and self.embedding_engine.enabled)

        if not use_new and not use_old:
            return None

        sigma = float(self.w_cfg.get("noise_sigma", 0.01))
        do_noise = force_noise or (sigma > 1e-9)

        interests = np.array([float(c.get("interest", 0.5)) for c in candidates], dtype=float)
        if len(interests) == 0:
            return None

        # stable softmax
        exp_shift = np.exp(interests - np.max(interests))
        weights = exp_shift / np.sum(exp_shift)

        if do_noise:
            use_sigma = sigma if not force_noise else max(sigma, 0.05)
            noise = np.random.normal(0.0, use_sigma, size=len(weights))
            weights = weights + noise
            weights = np.clip(weights, 0.0, None)
            wsum = np.sum(weights)
            if wsum > 1e-12:
                weights = weights / wsum

        # fetch vectors
        valid_vecs: list[np.ndarray] = []
        valid_ws: list[float] = []
        for i, c in enumerate(candidates):
            try:
                if use_new:
                    vec = await self.cognitive_embedding.get_embedding(c["id"])
                else:
                    vec = await self.embedding_engine.get_embedding(c["id"])
                if vec and len(vec) > 0:
                    v = np.asarray(vec, dtype=float)
                    valid_vecs.append(v)
                    valid_ws.append(float(weights[i]))
            except Exception as e:
                logger.debug(f"get_embedding failed for wander seed {c.get('id')}: {e}")
                continue

        if not valid_vecs:
            return None

        valid_ws_arr = np.array(valid_ws, dtype=float)
        wsum = np.sum(valid_ws_arr)
        if wsum > 1e-12:
            valid_ws_arr = valid_ws_arr / wsum

        # convex combination
        dim = len(valid_vecs[0])
        synth = np.zeros(dim, dtype=float)
        for w, v in zip(valid_ws_arr, valid_vecs):
            if len(v) == dim:
                synth += w * v

        # L2 normalize
        nrm = np.linalg.norm(synth)
        if nrm > 1e-12:
            synth = synth / nrm
        else:
            return None

        return synth.tolist()

    # ---------------------------------------------------------
    # Main entry point
    # ---------------------------------------------------------

    async def run_wander(
        self,
        top_k: int = 5,
        force_noise: bool = False,
        *,
        strategy: str = "random",
        context_query: str | None = None,
        context_keywords: list[str] | None = None,
        multi_hop: bool = False,
        max_hops: int = 2,
    ) -> WanderResult:
        """
        Full wander pipeline: candidates -> mix -> vector search.

        Returns WanderResult dataclass (unified API+MCP format).
        """
        result = WanderResult(strategy=strategy)

        # 1. Select candidate seeds
        cands = await self.get_wander_candidates(
            strategy=strategy,
            context_query=context_query,
            context_keywords=context_keywords,
        )
        result.seed_ids = [c["id"] for c in cands]
        result.seeds = [
            WanderSeed(
                item_id=c["id"],
                item_type=c.get("item_type", "summary"),
                title=c.get("title", ""),
                category=c.get("category", ""),
                interest=c.get("interest", 0.5),
                days_idle=c.get("days_idle", 0.0),
            )
            for c in cands
        ]

        if not cands:
            result.message = "No eligible wander candidates (check min_interest, min_idle_days, or embedding availability)"
            return result

        # 2. Mix embeddings into synthetic query vector
        synth = await self.mix_embeddings(cands, force_noise=force_noise)
        if not synth:
            result.message = "Failed to mix embeddings (no valid vectors found)"
            return result

        # 3. Vector search
        min_cos = float(self.w_cfg.get("min_cosine", 0.55))
        use_new = bool(self.cognitive_embedding and self.cognitive_embedding.enabled)

        try:
            if use_new:
                raw_hits = await self.cognitive_embedding.search_by_vector(
                    synth, top_k=max(top_k, 1), min_cosine=min_cos,
                    item_type="summary",
                )
                # (item_id, item_type, sim)
            else:
                raw_hits = await self.embedding_engine.search_by_vector(
                    synth, top_k=max(top_k, 1), min_cosine=min_cos,
                )
                # (bucket_id, sim) -> normalize to 3-tuple
                raw_hits = [(hid, "bucket", sim) for hid, sim in raw_hits]
        except Exception as e:
            logger.warning(f"search_by_vector in run_wander failed: {e}")
            result.message = f"Vector search failed: {e}"
            return result

        # 4. Phase 2.4: Multi-hop wander chain
        if multi_hop and raw_hits and max_hops > 1:
            raw_hits = await self._multi_hop_wander(
                raw_hits, synth, top_k, min_cos, max_hops,
            )
            result.multi_hop = True
            result.hops_used = max_hops

        # 5. Enrich hits with card metadata
        hits: list[dict] = []
        for hid, itype, sim in raw_hits:
            hit = {"item_id": hid, "item_type": itype, "similarity": sim}
            # Try to resolve title/category from cognitive_store
            if self.cognitive_store and itype == "summary":
                try:
                    card = await self.cognitive_store.get_summary(hid)
                    if card:
                        hit["title"] = card.title
                        hit["category"] = card.category
                        hit["excerpt"] = (card.excerpt or card.summary or "")[:200]
                        hit["keywords"] = card.keywords or []
                except Exception:
                    pass
            hits.append(hit)

        result.hits = [
            WanderHit(
                item_id=h.get("item_id", ""),
                item_type=h.get("item_type", "summary"),
                title=h.get("title", h.get("item_id", "")),
                similarity=h.get("similarity", 0.0),
                category=h.get("category", ""),
                excerpt=h.get("excerpt", ""),
                keywords=h.get("keywords", []),
            )
            for h in hits
            if h.get("similarity", 0) > 0
        ]

        # 6. Update tabu list with this round's seeds
        self._tabu_add(result.seed_ids)
        self._tabu_decay()

        return result

    # ---------------------------------------------------------
    # Multi-hop wander (Phase 2.4)
    # ---------------------------------------------------------

    async def _multi_hop_wander(
        self,
        initial_hits: list[tuple[str, str, float]],
        anchor_vec: list[float],
        top_k: int,
        min_cos: float,
        max_hops: int,
    ) -> list[tuple[str, str, float]]:
        """
        Chain wander: use top hits as new seeds, re-mix, re-search.
        Anchor fidelity check: stop if synthetic vector drifts too far from original.
        """
        all_hits: dict[str, tuple[str, str, float]] = {}
        for hid, itype, sim in initial_hits:
            all_hits[hid] = (hid, itype, sim)

        current_synth = list(anchor_vec)
        use_new = bool(self.cognitive_embedding and self.cognitive_embedding.enabled)
        anchor = np.asarray(anchor_vec, dtype=float)

        for hop in range(1, max_hops):
            # Take top 3 hits as next seeds
            next_seeds = initial_hits[:3]
            next_vecs: list[np.ndarray] = []
            for hid, _, _ in next_seeds:
                try:
                    if use_new:
                        vec = await self.cognitive_embedding.get_embedding(hid)
                    else:
                        vec = await self.embedding_engine.get_embedding(hid)
                    if vec:
                        next_vecs.append(np.asarray(vec, dtype=float))
                except Exception:
                    continue

            if not next_vecs:
                break

            # Blend: decay * old + mean of new seeds
            decay_weight = 0.6 ** hop
            mean_new = np.mean(next_vecs, axis=0)
            current_arr = np.asarray(current_synth, dtype=float)
            blended = decay_weight * current_arr + (1.0 - decay_weight) * mean_new
            norm = np.linalg.norm(blended)
            if norm > 1e-12:
                blended = blended / norm
            current_synth = blended.tolist()

            # Anchor fidelity check
            from cognitive_embedding import CognitiveEmbeddingStore
            fidelity = CognitiveEmbeddingStore.cosine_similarity(anchor.tolist(), current_synth)
            if fidelity < 0.4:
                logger.debug(f"Multi-hop wander stopped at hop {hop}: fidelity={fidelity:.3f} < 0.4")
                break

            # Search with new synthetic vector
            try:
                if use_new:
                    new_hits = await self.cognitive_embedding.search_by_vector(
                        current_synth, top_k=top_k, min_cosine=min_cos,
                        item_type="summary",
                    )
                else:
                    raw = await self.embedding_engine.search_by_vector(
                        current_synth, top_k=top_k, min_cosine=min_cos,
                    )
                    new_hits = [(hid, "bucket", sim) for hid, sim in raw]
            except Exception:
                break

            dedup_count = 0
            for hid, itype, sim in new_hits:
                if hid not in all_hits:
                    all_hits[hid] = (hid, itype, sim)
                else:
                    dedup_count += 1

            if dedup_count == len(new_hits):
                # No new discoveries this hop, stop
                break

            initial_hits = new_hits

        # Sort merged results by similarity
        merged = sorted(all_hits.values(), key=lambda x: x[2], reverse=True)
        return merged[:top_k]


# ── Helpers ─────────────────────────────────────────────────

def _safe_json_list(raw: str | None) -> list:
    if not raw:
        return []
    try:
        import json
        val = json.loads(raw)
        return val if isinstance(val, list) else []
    except Exception:
        return []


def _safe_json_dict(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        import json
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except Exception:
        return {}
