# ============================================================
# Module: Knowledge Engine (knowledge_engine.py)
# 模块：知识引擎
#
# Dual knowledge engine for tech knowledge and discussion insights.
# 双通道知识引擎：技术知识 + 讨论观点。
#
# Features:
#   - query_tech(): semantic + keyword retrieval of code/debug/decision knowledge
#   - query_discussion(): retrieve viewpoints, stances, argument chains
#   - feedback(): confidence-based learning (was_useful → +0.1, useless → -0.05)
#   - upgrade(): merge new info into existing knowledge (version +1)
#   - list_knowledge(): paginated listing by category/domain/language
#
# Depended on by: server.py, api.py
# Separate from persona memory surfacing — see docs/surfacing_pipeline.md § knowledge_engine.
# ============================================================

import os
import logging
from datetime import datetime
from typing import Optional

from utils import now_iso, SimpleBM25, compute_bm25_scores, clamp_score

logger = logging.getLogger("reverie.knowledge")

ALLOWED_CATEGORIES = {
    "tech": ["code", "debug", "decision", "tip", "architecture"],
    "discussion": ["claim", "debate", "decision_rationale", "insight", "framework"],
}


class KnowledgeEngine:
    """
    Dual-channel knowledge base with retrieval, feedback learning, and upgrade.
    双通道知识库，支持检索、反馈学习和知识升级。
    """

    def __init__(self, config: dict, bucket_mgr, embedding_engine=None):
        self.config = config
        self.bucket_mgr = bucket_mgr
        self.embedding_engine = embedding_engine
        self.knowledge_cfg = config.get("knowledge", {})

        # Retrieval weights
        self.bm25_weight = self.knowledge_cfg.get("bm25_weight", 0.2)
        self.recency_gamma = self.knowledge_cfg.get("recency_gamma", 0.05)
        self.max_results = self.knowledge_cfg.get("max_results", 10)

        # Feedback learning
        self.feedback_boost = self.knowledge_cfg.get("feedback_boost", 0.1)
        self.feedback_penalty = self.knowledge_cfg.get("feedback_penalty", 0.05)
        self.min_confidence = self.knowledge_cfg.get("min_confidence", 0.2)
        self.max_confidence = self.knowledge_cfg.get("max_confidence", 1.0)

    # ============================================================
    # Query Interface / 检索接口
    # ============================================================

    async def query_tech(
        self,
        query: str,
        limit: int = None,
        category: str = None,
        language: str = None,
        level: str = None,
        min_confidence: float = None,
    ) -> list[dict]:
        """
        Retrieve tech knowledge matching the query.
        检索匹配查询的技术知识。

        Filters: category (code/debug/decision/tip/architecture),
                 language (python/typescript/...),
                 level (beginner/intermediate/advanced).
        """
        limit = limit or self.max_results
        min_conf = min_confidence if min_confidence is not None else self.min_confidence

        # Get all knowledge buckets
        all_knowledge = await self.bucket_mgr.list_all(include_archive=False)
        tech_items = [
            b for b in all_knowledge
            if b["metadata"].get("type") in ("knowledge", "dynamic")
            and self._is_tech_domain(b["metadata"].get("domain", []))
        ]

        if not tech_items:
            return []

        # Apply filters
        if category:
            tech_items = [
                t for t in tech_items
                if self._get_meta(t["metadata"], "category") == category
            ]
        if language:
            tech_items = [
                t for t in tech_items
                if self._get_meta(t["metadata"], "language") == language
            ]
        if level:
            tech_items = [
                t for t in tech_items
                if self._get_meta(t["metadata"], "level") == level
            ]

        # Filter by confidence
        tech_items = [
            t for t in tech_items
            if float(self._get_meta(t["metadata"], "confidence", 0.7)) >= min_conf
        ]

        if not tech_items:
            return []

        # Score: BM25 keyword + embedding cosine (if available)
        results = await self._score_and_rank(query, tech_items, limit)

        # Increment retrieval_count for all returned items
        await self._increment_retrieval_count([r["id"] for r in results])

        return results

    async def query_discussion(
        self,
        query: str,
        limit: int = None,
        category: str = None,
        stance: str = None,
        argument_strength: str = None,
        min_confidence: float = None,
    ) -> list[dict]:
        """
        Retrieve discussion knowledge matching the query.
        检索匹配查询的讨论观点。

        Filters: category (claim/debate/decision_rationale/insight/framework),
                 stance (pro/con/neutral/synthesis),
                 argument_strength (weak/moderate/strong).
        """
        limit = limit or self.max_results
        min_conf = min_confidence if min_confidence is not None else self.min_confidence

        all_knowledge = await self.bucket_mgr.list_all(include_archive=False)
        discussion_items = [
            b for b in all_knowledge
            if b["metadata"].get("type") in ("knowledge", "dynamic")
            and self._is_discussion_domain(b["metadata"].get("domain", []))
        ]

        if not discussion_items:
            return []

        if category:
            discussion_items = [
                d for d in discussion_items
                if self._get_meta(d["metadata"], "category") == category
            ]
        if stance:
            discussion_items = [
                d for d in discussion_items
                if self._get_meta(d["metadata"], "stance") == stance
            ]
        if argument_strength:
            discussion_items = [
                d for d in discussion_items
                if self._get_meta(d["metadata"], "argument_strength") == argument_strength
            ]

        discussion_items = [
            d for d in discussion_items
            if float(self._get_meta(d["metadata"], "confidence", 0.7)) >= min_conf
        ]

        if not discussion_items:
            return []

        results = await self._score_and_rank(query, discussion_items, limit)

        await self._increment_retrieval_count([r["id"] for r in results])

        return results

    async def list_knowledge(
        self,
        domain: str = None,
        category: str = None,
        sort_by: str = "importance_desc",
        limit: int = 50,
    ) -> list[dict]:
        """
        List knowledge items with filtering.
        列出知识条目，支持按域/分类过滤和排序。

        sort_by: importance_desc | confidence_desc | retrieval_desc | created_desc
        """
        all_knowledge = await self.bucket_mgr.list_all(include_archive=False)
        items = [
            b for b in all_knowledge
            if b["metadata"].get("type") in ("knowledge",)
        ]

        if domain:
            items = [i for i in items if domain in (i["metadata"].get("domain") or [])]
        if category:
            items = [i for i in items if self._get_meta(i["metadata"], "category") == category]

        # Sort
        if sort_by == "confidence_desc":
            items.sort(key=lambda b: float(self._get_meta(b["metadata"], "confidence", 0)), reverse=True)
        elif sort_by == "retrieval_desc":
            items.sort(key=lambda b: int(self._get_meta(b["metadata"], "retrieval_count", 0)), reverse=True)
        elif sort_by == "created_desc":
            items.sort(key=lambda b: b["metadata"].get("created", ""), reverse=True)
        else:  # importance_desc
            items.sort(key=lambda b: int(b["metadata"].get("importance", 0)), reverse=True)

        return items[:limit]

    # ============================================================
    # Feedback Learning / 反馈学习
    # ============================================================

    async def feedback(self, bucket_id: str, was_useful: bool) -> dict:
        """
        User feedback on a knowledge item.
        用户对知识条目的反馈。

        was_useful=True  → confidence + feedback_boost (default +0.1)
        was_useful=False → confidence - feedback_penalty (default -0.05)
        Also increments feedback_count.
        """
        bucket = await self.bucket_mgr.get(bucket_id)
        if not bucket:
            return {"error": f"Knowledge item not found: {bucket_id}"}

        metadata = bucket["metadata"]
        current_conf = float(self._get_meta(metadata, "confidence", 0.7))
        feedback_count = int(self._get_meta(metadata, "feedback_count", 0)) + 1

        if was_useful:
            new_conf = clamp_score(
                current_conf + self.feedback_boost,
                self.min_confidence,
                self.max_confidence,
            )
        else:
            new_conf = clamp_score(
                current_conf - self.feedback_penalty,
                self.min_confidence,
                self.max_confidence,
            )

        await self.bucket_mgr.update(
            bucket_id,
            custom_scores={
                "confidence": round(new_conf, 2),
                "feedback_count": feedback_count,
            },
        )

        logger.info(
            f"Knowledge feedback {bucket_id}: {current_conf:.2f} → {new_conf:.2f} "
            f"({'useful' if was_useful else 'not_useful'})"
        )

        return {
            "id": bucket_id,
            "title": metadata.get("name", bucket_id),
            "confidence_before": current_conf,
            "confidence_after": new_conf,
            "feedback_count": feedback_count,
        }

    # ============================================================
    # Knowledge Upgrade / 知识升级
    # ============================================================

    async def upgrade(
        self,
        bucket_id: str,
        new_info: str,
        dehydrator=None,
    ) -> dict:
        """
        Upgrade existing knowledge with new information.
        用新信息升级已有知识。

        Uses LLM merge (if dehydrator available) to produce updated content,
        increments version number and resets confidence accordingly.
        """
        bucket = await self.bucket_mgr.get(bucket_id)
        if not bucket:
            return {"error": f"Knowledge item not found: {bucket_id}"}

        metadata = bucket["metadata"]
        old_content = bucket["content"]
        old_version = int(self._get_meta(metadata, "version", 1))

        if dehydrator and dehydrator.api_available:
            try:
                merged = await dehydrator.merge(old_content, new_info)
                api_called = True
            except Exception as e:
                logger.warning(f"LLM merge failed during knowledge upgrade: {e}")
                merged = f"{old_content}\n\n---\n\n## 更新 ({now_iso()[:10]})\n{new_info}"
                api_called = False
        else:
            merged = f"{old_content}\n\n---\n\n## 更新 ({now_iso()[:10]})\n{new_info}"
            api_called = False

        # Upgrade: version +1, confidence reset to 0.75 (canonical after human review)
        new_version = old_version + 1
        await self.bucket_mgr.update(
            bucket_id,
            content=merged,
            custom_scores={
                "confidence": 0.75,
                "version": new_version,
            },
        )

        logger.info(
            f"Knowledge upgraded {bucket_id}: v{old_version} → v{new_version} "
            f"(LLM merge: {api_called})"
        )

        return {
            "id": bucket_id,
            "title": metadata.get("name", bucket_id),
            "version_before": old_version,
            "version_after": new_version,
            "llm_merged": api_called,
        }

    # ============================================================
    # Stats / 统计
    # ============================================================

    async def stats(self) -> dict:
        """Return knowledge engine statistics."""
        all_items = await self.bucket_mgr.list_all(include_archive=False)
        tech = [b for b in all_items if self._is_tech_domain(b["metadata"].get("domain", []))]
        disc = [b for b in all_items if self._is_discussion_domain(b["metadata"].get("domain", []))]

        def _avg(items, key, default=0.0):
            vals = [float(self._get_meta(b["metadata"], key, default)) for b in items]
            return round(sum(vals) / len(vals), 2) if vals else 0.0

        def _count_by(items, key):
            counts = {}
            for b in items:
                v = self._get_meta(b["metadata"], key, "unknown")
                counts[v] = counts.get(v, 0) + 1
            return counts

        return {
            "tech": {
                "total": len(tech),
                "avg_confidence": _avg(tech, "confidence", 0.7),
                "avg_importance": _avg(tech, "importance", 5),
                "total_retrievals": sum(int(self._get_meta(b["metadata"], "retrieval_count", 0)) for b in tech),
                "by_category": _count_by(tech, "category"),
                "by_language": _count_by(tech, "language"),
            },
            "discussion": {
                "total": len(disc),
                "avg_confidence": _avg(disc, "confidence", 0.7),
                "avg_importance": _avg(disc, "importance", 5),
                "total_retrievals": sum(int(self._get_meta(b["metadata"], "retrieval_count", 0)) for b in disc),
                "by_category": _count_by(disc, "category"),
                "by_stance": _count_by(disc, "stance"),
            },
        }

    # ============================================================
    # Internal Helpers
    # ============================================================

    async def _score_and_rank(
        self, query: str, candidates: list[dict], limit: int
    ) -> list[dict]:
        """BM25 + optional embedding cosine → fused ranking."""
        if not candidates:
            return []

        # BM25 keyword scoring
        corpus = {b["id"]: b["content"] for b in candidates}
        try:
            bm25 = SimpleBM25(corpus)
            bm25_scores = compute_bm25_scores(query, bm25)
        except Exception:
            bm25_scores = {b["id"]: 0.0 for b in candidates}

        # Embedding cosine (if available)
        cosine_scores = {}
        if self.embedding_engine and self.embedding_engine.enabled:
            try:
                query_emb = await self.embedding_engine._generate_embedding(query)
                if query_emb:
                    for b in candidates:
                        stored = await self.embedding_engine.get_embedding(b["id"])
                        if stored:
                            sim = self.embedding_engine._cosine_similarity(query_emb, stored)
                            cosine_scores[b["id"]] = sim
            except Exception as e:
                logger.warning(f"Knowledge embedding search failed: {e}")

        # Fuse scores
        from utils import recency_multiplier
        alpha = self.bm25_weight

        results = []
        for b in candidates:
            bid = b["id"]
            bm25_s = bm25_scores.get(bid, 0.0)
            cos_s = cosine_scores.get(bid, 0.0)
            fused = alpha * bm25_s + (1 - alpha) * cos_s

            # Recency boost (mild - knowledge doesn't decay like personal memory)
            days_since_active = 0
            try:
                last_active = b["metadata"].get("last_active", "")
                if last_active:
                    from datetime import datetime
                    la = datetime.fromisoformat(last_active.replace("Z", "+00:00"))
                    days_since_active = (datetime.utcnow() - la.replace(tzinfo=None)).days
            except Exception:
                pass
            recency = recency_multiplier(days_since_active, self.recency_gamma)

            # Confidence bonus: higher confidence → slight ranking boost
            confidence = float(self._get_meta(b["metadata"], "confidence", 0.7))
            confidence_bonus = 1.0 + (confidence - 0.5) * 0.2  # ±10% swing

            final_score = fused * recency * confidence_bonus
            results.append({
                **b,
                "score": round(final_score, 4),
                "bm25_score": round(bm25_s, 4),
                "cosine_score": round(cos_s, 4),
            })

        results.sort(key=lambda x: x["score"], reverse=True)
        return results[:limit]

    async def _increment_retrieval_count(self, bucket_ids: list[str]):
        """Increment retrieval_count for knowledge items."""
        for bid in bucket_ids:
            try:
                bucket = await self.bucket_mgr.get(bid)
                if bucket:
                    count = int(self._get_meta(bucket["metadata"], "retrieval_count", 0)) + 1
                    await self.bucket_mgr.update(
                        bid,
                        custom_scores={"retrieval_count": count},
                    )
            except Exception:
                pass

    @staticmethod
    def _get_meta(metadata: dict, key: str, default=0):
        """Read a knowledge metadata field (prefer custom_scores, fallback to top-level)."""
        cs = metadata.get("custom_scores") or {}
        if isinstance(cs, dict) and key in cs:
            return cs[key]
        return metadata.get(key, default)

    @staticmethod
    def _is_tech_domain(domains: list[str]) -> bool:
        return bool(domains) and "tech" in [d.lower() if isinstance(d, str) else d for d in domains]

    @staticmethod
    def _is_discussion_domain(domains: list[str]) -> bool:
        return bool(domains) and "discussion" in [d.lower() if isinstance(d, str) else d for d in domains]
