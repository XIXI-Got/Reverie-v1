# ============================================================
# Module: Search Pipeline (search_pipeline.py)
# 模块：统一搜索流水线
#
# Unifies 4 independent search paths into a single configurable
# pipeline with composable stages.
# 将 4 条独立搜索路径统一为可配置的多阶段流水线。
#
# Stages (each can be enabled/disabled via config):
#   pre_filter   — domain filter + optional embedding pre-filter
#   embedding    — vector/embedding cosine similarity scoring
#   bm25         — BM25 keyword scoring (Phase 7)
#   ranking      — multi-dimensional ranking (topic + emotion +
#                  time + importance) with custom tag boost
#   diffusion    — chain/topic-index surfacing + diffusion
# ============================================================

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from utils import (
    compute_retrieval_scores,
    _safe_days_since,
    recency_multiplier,
)

if TYPE_CHECKING:
    from bucket_manager import BucketManager

logger = logging.getLogger("ripple.search_pipeline")


class SearchPipeline:
    """
    Unified search pipeline with composable stages.

    Constructor takes a BucketManager and optional base config.
    Each execution can override per-call params via execute(**overrides).

    Config keys (all optional):
        stages: list[str]
            Stage names to enable in order:
            ["pre_filter", "embedding", "bm25", "ranking", "diffusion"]
        limit: int
            Max results to return (default: bm.max_results).
        domain_filter: list[str] | None
        query_valence / query_arousal: float | None
        min_cosine: float
            Minimum cosine threshold for vector search (default 0.8).
        tag_coarse_fuzz: int
            Fuzz threshold for tag coarse gate (default 28).
        recency_weight: float
            Recency boost weight (default 0.08).
        use_tag_gate: bool
            Enable tag coarse gate (default True).
        alpha: float
            BM25 weight for fusion with cosine (default from config).
        gamma: float
            Recency decay gamma (default from config).
        surface_config: dict | None
            Config for surfacing (chain/ref) stage.
    """

    # Stage name constants
    PRE_FILTER = "pre_filter"
    EMBEDDING = "embedding"
    BM25 = "bm25"
    FUSION = "fusion"          # Phase 7 style: BM25 + cosine fusion + recency
    RANKING = "ranking"        # Legacy multi-dim ranking (topic + emotion + time + importance)
    DIFFUSION = "diffusion"

    def __init__(self, bucket_manager: BucketManager, config: dict | None = None):
        self.bm = bucket_manager
        self.config = config or {}

    async def execute(
        self,
        query: str,
        **overrides,
    ) -> list[dict]:
        """
        Run the configured search pipeline and return results.

        Parameters override the base config for this single execution.
        """
        if not query or not str(query).strip():
            return []

        cfg = {**self.config, **overrides}
        stages = cfg.get("stages", [self.PRE_FILTER, self.EMBEDDING, self.BM25, self.RANKING])
        limit = int(cfg.get("limit", self.bm.max_results))

        # --- Stage 1: Pre-filter (domain + optional embedding) ---
        candidates = await self._stage_pre_filter(query, cfg)

        if not candidates:
            return []

        # --- Stage 2: Embedding / vector search ---
        cosine_map: dict[str, float] = {}
        if self.EMBEDDING in stages:
            cosine_map = await self._stage_embedding(query, candidates, cfg)

        # --- Stage 3: BM25 keyword scoring ---
        bm25_map: dict[str, float] = {}
        if self.BM25 in stages:
            bm25_map = await self._stage_bm25(query, candidates, cfg)

        # --- Stage 4: Phase 7 fusion (BM25 + cosine + recency) ---
        if self.FUSION in stages:
            results = self._stage_fusion(query, candidates, cosine_map, bm25_map, cfg)
        elif self.RANKING in stages:
            results = self._stage_ranking(query, candidates, cosine_map, bm25_map, cfg)
        else:
            # Fallback: use cosine-only or retrieval-score ordering
            results = self._apply_default_ordering(query, candidates, cosine_map, cfg)

        # --- Stage 5: Diffusion / chain surfacing ---
        if self.DIFFUSION in stages:
            results = await self._stage_diffusion(query, results, cfg)

        return results[:limit]

    # ---------------------------------------------------------
    # Stage implementations
    # ---------------------------------------------------------

    async def _stage_pre_filter(
        self,
        query: str,
        cfg: dict,
    ) -> list[dict]:
        """
        Apply domain pre-filter + optional embedding pre-filter.
        Returns candidate buckets (with metadata + content).
        """
        all_buckets = await self.bm.list_all(include_archive=False)
        if not all_buckets:
            return []

        # Domain pre-filter
        domain_filter = cfg.get("domain_filter")
        if domain_filter:
            fset = {d.lower() for d in domain_filter}
            candidates = [
                b for b in all_buckets
                if {str(x).lower() for x in (b.get("metadata", {}).get("domain") or [])} & fset
            ]
            # Fall back to full set if pre-filter yields nothing
            if not candidates:
                candidates = all_buckets
        else:
            candidates = all_buckets

        # Optional embedding pre-filter (performance: shrink candidate set)
        ee = self.bm.embedding_engine
        if ee and getattr(ee, "enabled", False):
            try:
                # Use a generous top_k to avoid over-filtering
                top_k = max(80, len(candidates) * 2) if len(candidates) > 1 else 80
                vec_hits = await ee.search_similar(query, top_k=top_k)
                if vec_hits:
                    vids = {bid for bid, _ in vec_hits}
                    emb_cand = [b for b in candidates if b.get("id") in vids]
                    if emb_cand:
                        candidates = emb_cand
            except Exception as e:
                logger.warning(f"[SearchPipeline] Embedding pre-filter failed: {e}")

        return candidates

    async def _stage_embedding(
        self,
        query: str,
        candidates: list[dict],
        cfg: dict,
    ) -> dict[str, float]:
        """Compute cosine similarity scores for candidate buckets."""
        ee = self.bm.embedding_engine
        if not ee or not getattr(ee, "enabled", False):
            return {}

        try:
            top_k = cfg.get("embedding_top_k", max(100, len(candidates) if candidates else 100))
            vecs = await ee.search_similar(query, top_k=top_k)
            return {bid: float(sim) for bid, sim in (vecs or [])}
        except Exception as e:
            logger.warning(f"[SearchPipeline] Embedding stage failed: {e}")
            return {}

    async def _stage_bm25(
        self,
        query: str,
        candidates: list[dict],
        cfg: dict,
    ) -> dict[str, float]:
        """Compute BM25 keyword scores for candidate buckets."""
        try:
            scores = compute_retrieval_scores(
                query=query,
                buckets=candidates,
                cosine_map={},  # pure BM25
                alpha=1.0,
                gamma=0.0,
            )
            return scores
        except Exception as e:
            logger.warning(f"[SearchPipeline] BM25 stage failed: {e}")
            return {}

    async def _stage_fusion(
        self,
        query: str,
        candidates: list[dict],
        cosine_map: dict[str, float],
        bm25_map: dict[str, float],
        cfg: dict,
    ) -> list[dict]:
        """
        Phase 7 style fusion: BM25 + cosine with recency boost.
        Exactly replicates hybrid_search() original behavior.
        Uses compute_retrieval_scores from utils.
        Returns buckets with 'retrieval_score' and 'score' fields.
        """
        alpha = cfg.get("alpha")
        gamma = cfg.get("gamma")
        alpha = alpha if alpha is not None else float(
            self.bm.retrieval_cfg.get("bm25_weight", 0.3)
        )
        gamma = gamma if gamma is not None else float(
            self.bm.retrieval_cfg.get("recency_gamma", 0.1)
        )

        retrieval_scores = compute_retrieval_scores(
            query=query,
            buckets=candidates,
            cosine_map=cosine_map,
            alpha=alpha,
            gamma=gamma,
        )

        results: list[dict] = []
        floor = 0.01
        for b in candidates:
            bid = b.get("id", "")
            rscore = retrieval_scores.get(bid, 0.0)
            if rscore >= floor:
                bb = dict(b)
                bb["retrieval_score"] = round(rscore, 4)
                bb["score"] = round(rscore * 100, 2)
                results.append(bb)

        results.sort(key=lambda x: x.get("retrieval_score", 0.0), reverse=True)
        limit = int(cfg.get("limit", self.bm.max_results))
        return results[:limit]

    def _stage_ranking(
        self,
        query: str,
        candidates: list[dict],
        cosine_map: dict[str, float],
        bm25_map: dict[str, float],
        cfg: dict,
    ) -> list[dict]:
        """
        Multi-dimensional ranking: topic + emotion + time + importance.
        Optionally fuses BM25 and cosine before the weighted ranking.
        Returns buckets with 'score' field attached (0-100).
        """
        domain_filter = cfg.get("domain_filter")
        q_valence = cfg.get("query_valence")
        q_arousal = cfg.get("query_arousal")
        alpha = cfg.get("alpha")
        gamma = cfg.get("gamma")

        results: list[dict] = []
        for bucket in candidates:
            meta = bucket.get("metadata", {})

            try:
                # Dim 1: topic relevance
                topic_score = self.bm._calc_topic_score(query, bucket)

                # Dim 2: emotion resonance
                emotion_score = self.bm._calc_emotion_score(q_valence, q_arousal, meta)

                # Dim 3: time proximity
                time_score = self.bm._calc_time_score(meta)

                # Dim 4: importance
                importance_score = max(1, min(10, int(meta.get("importance", 5)))) / 10.0

                # Weighted sum
                total = (
                    topic_score * self.bm.w_topic
                    + emotion_score * self.bm.w_emotion
                    + time_score * self.bm.w_time
                    + importance_score * self.bm.w_importance
                )
                weight_sum = self.bm.w_topic + self.bm.w_emotion + self.bm.w_time + self.bm.w_importance
                normalized = (total / weight_sum) * 100 if weight_sum > 0 else 0

                # Custom tag scores boost
                custom_boost = self.bm._calc_custom_tag_boost(meta)
                final_score = min(100.0, normalized + custom_boost)

                # Optional: fuse BM25/cosine into final score
                bid = bucket.get("id", "")
                if bid in cosine_map and bid in bm25_map:
                    # Blend cosine + BM25 into existing score (like hybrid)
                    alpha_actual = alpha if alpha is not None else float(
                        self.bm.retrieval_cfg.get("bm25_weight", 0.3)
                    )
                    gamma_actual = gamma if gamma is not None else float(
                        self.bm.retrieval_cfg.get("recency_gamma", 0.1)
                    )
                    days = _safe_days_since(meta)
                    rec = recency_multiplier(days, gamma=gamma_actual)
                    fused = (
                        alpha_actual * cosine_map[bid]
                        + (1 - alpha_actual) * bm25_map[bid]
                    ) * rec
                    # Blend fused score into final
                    final_score = min(100.0, final_score * 0.5 + fused * 50)

                if final_score >= self.bm.fuzzy_threshold:
                    if meta.get("resolved", False):
                        final_score *= 0.3
                    bucket["score"] = round(final_score, 2)
                    results.append(bucket)

            except Exception as e:
                logger.warning(
                    f"[SearchPipeline] Scoring failed for bucket {bucket.get('id', '?')}: {e}"
                )
                continue

        results.sort(key=lambda x: x.get("score", 0.0), reverse=True)
        return results

    def _apply_default_ordering(
        self,
        query: str,
        candidates: list[dict],
        cosine_map: dict[str, float],
        cfg: dict,
    ) -> list[dict]:
        """
        Default ordering when ranking stage is disabled.
        Uses cosine score (with recency boost) or falls back to metadata sort.
        """
        min_cos = float(cfg.get("min_cosine", 0.8))
        tag_fuzz = int(cfg.get("tag_coarse_fuzz", 28))
        bypass = float(cfg.get("cosine_bypass", 0.70))
        rec_w = float(cfg.get("recency_weight", 0.08))
        use_tag_gate = bool(cfg.get("use_tag_gate", True))
        domain_filter = cfg.get("domain_filter")
        domain_set = {d.lower() for d in domain_filter} if domain_filter else None

        results: list[dict] = []
        for bucket in candidates:
            bid = bucket.get("id", "")
            meta = bucket.get("metadata", {})
            cosine = cosine_map.get(bid, 0.0)

            # Skip feel type
            if meta.get("type") == "feel":
                continue

            # Domain filter
            if domain_set:
                bdoms = {str(x).lower() for x in (meta.get("domain") or [])}
                if bdoms and not (bdoms & domain_set):
                    continue

            # Tag coarse gate
            if cosine < bypass and use_tag_gate and not self.bm._passes_tag_coarse_gate(
                query, meta, tag_fuzz
            ):
                continue

            # Recency boost
            days = _safe_days_since(meta)
            rec = recency_multiplier(days, gamma=0.1)
            rec_boost = 1.0 + (rec - 1.0) * max(0.0, min(0.3, rec_w))
            score = cosine * rec_boost

            bb = dict(bucket)
            bb["retrieval_score"] = round(score, 4)
            bb["cosine_score"] = round(cosine, 4)
            bb["score"] = round(score * 100, 2)
            bb["vector_match"] = True
            results.append(bb)

        results.sort(key=lambda x: x.get("retrieval_score", 0.0), reverse=True)
        return results

    async def _stage_diffusion(
        self,
        query: str,
        candidates: list[dict],
        cfg: dict,
    ) -> list[dict]:
        """
        Diffusion activation / chain surfacing stage.
        Delegates to ChainSurfacing or ref_resolver for v2 flow.
        """
        surface_config = cfg.get("surface_config") or cfg
        chains_cfg = surface_config.get("chains", {}) or {}
        limit = int(cfg.get("limit", self.bm.max_results))

        if chains_cfg.get("enabled", True):
            try:
                from chain_surfacing import ChainSurfacing
                cs = ChainSurfacing(surface_config)
                hits = await cs.surfacing_search(
                    self.bm, query, limit=max(limit, 8), config=surface_config,
                )
                if hits:
                    return hits
            except Exception as e:
                logger.warning(f"[SearchPipeline] Diffusion/chain stage failed: {e}")

        try:
            from ref_resolver import surfacing_search_with_refs
            return await surfacing_search_with_refs(
                self.bm, query, limit=max(limit, 8), config=surface_config,
            )
        except Exception as e:
            logger.warning(f"[SearchPipeline] Diffusion/ref fallback failed: {e}")
            return candidates[:limit]


# ---------------------------------------------------------
# Config presets for backward compatibility
# 向后兼容的配置预设
# ---------------------------------------------------------

def search_config(**overrides) -> dict:
    """Config for legacy multi-dimensional search()."""
    base = {
        "stages": [SearchPipeline.PRE_FILTER, SearchPipeline.EMBEDDING, SearchPipeline.RANKING],
    }
    base.update(overrides)
    return base


def hybrid_config(**overrides) -> dict:
    """Config for Phase 7 hybrid_search()."""
    base = {
        "stages": [SearchPipeline.PRE_FILTER, SearchPipeline.EMBEDDING, SearchPipeline.FUSION],
    }
    base.update(overrides)
    return base


def vector_primary_config(**overrides) -> dict:
    """Config for vector_primary_search()."""
    base = {
        "stages": [SearchPipeline.PRE_FILTER, SearchPipeline.EMBEDDING],
    }
    base.update(overrides)
    return base


def surfacing_config(**overrides) -> dict:
    """Config for search_for_surfacing()."""
    base = {
        "stages": [SearchPipeline.PRE_FILTER, SearchPipeline.EMBEDDING, SearchPipeline.DIFFUSION],
    }
    base.update(overrides)
    return base
