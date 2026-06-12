# ============================================================
# Module: Topic Mixer (topic_mixer.py) — Phase 4
# 模块：话题混合器（向量漫游）
#
# Randomly samples "idle but interesting" memories (high custom_scores.interest,
# long time since last_active, not resolved/feel), mixes their embeddings via
# softmax(interest) + optional Gaussian noise into a synthetic unit vector,
# then uses it for cosine retrieval in embedding_engine (threshold from config).
# Results are annotated [wander: seed_id1,seed_id2,...] by caller.
#
# Core for wander() MCP tool: enables "serendipitous topic roaming".
# Not part of auto-surface; see docs/surfacing_pipeline.md § topic_mixer.
# ============================================================

import os
import random
import sqlite3
import logging
from datetime import datetime
from typing import Any

import numpy as np

from bucket_manager import BucketManager
from embedding_engine import EmbeddingEngine

logger = logging.getLogger("reverie.topic_mixer")


class TopicMixer:
    """
    Phase 4: Vector-based random topic mixing / wandering.
    从高兴趣、久未触达的记忆中随机采样，做 embedding 凸组合（带噪声），
    产生合成向量用于语义检索，找到“意想不到”的关联记忆。
    """

    def __init__(self, config: dict, bucket_mgr: BucketManager, embedding_engine: EmbeddingEngine):
        self.config = config or {}
        self.bucket_mgr = bucket_mgr
        self.embedding_engine = embedding_engine
        self.w_cfg: dict[str, Any] = self.config.get("wander", {}) or {}

    async def get_wander_candidates(self) -> list[dict]:
        """
        从 embeddings.db + 桶元数据中筛选符合条件的候选记忆：
          - custom_scores.interest >= wander.min_interest (默认 0.3)
          - 距 last_active 超过 wander.min_idle_days (默认 3)
          - 非 resolved、非 type=feel / chunk子块
          - 必须已在 embeddings.db 中有向量
        随机抽取最多 N 个（wander.sample_size，默认 5）
        返回: [{"id": str, "interest": float}, ...]
        """
        if not self.embedding_engine or not self.embedding_engine.enabled:
            return []

        min_interest = float(self.w_cfg.get("min_interest", 0.3))
        min_idle_days = float(self.w_cfg.get("min_idle_days", 3))
        sample_size = int(self.w_cfg.get("sample_size", 5))

        # 只考虑有 embedding 的桶（避免后续 mix 空）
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
            # Phase 2: skip non-main chunks (they lack full custom_scores)
            if btype == "chunk" and int(meta.get("chunk_index", 0)) != 0:
                continue

            cs = meta.get("custom_scores", {}) or {}
            try:
                interest = float(cs.get("interest", 0.5))
            except (TypeError, ValueError):
                interest = 0.5
            if interest < min_interest:
                continue

            # idle filter on last_active (activation / touch / retrieval hit time)
            last_str = meta.get("last_active", meta.get("created", ""))
            try:
                # robust parse (handle possible Z suffix from legacy)
                ls = str(last_str).replace("Z", "+00:00")
                last_dt = datetime.fromisoformat(ls)
                days_idle = max(0.0, (now - last_dt).total_seconds() / 86400.0)
                if days_idle < min_idle_days:
                    continue
            except (ValueError, TypeError):
                # if unparsable, treat as very old (eligible for wander)
                pass

            candidates.append({"id": bid, "interest": interest})

        if not candidates:
            return []

        k = min(sample_size, len(candidates))
        try:
            sampled = random.sample(candidates, k)
        except ValueError:
            sampled = candidates[:k]
        return sampled

    async def mix_embeddings(
        self, candidates: list[dict], force_noise: bool = False
    ) -> list[float] | None:
        """
        对抽取的候选做凸组合：
          权重 = softmax(interest scores) + 可选 N(0, noise_sigma) 高斯噪声
          噪声强度: config wander.noise_sigma (默认 0.01)
          force_noise=true 时强制施加噪声（即使 sigma=0 也用 0.05）
        返回 L2 归一化后的合成向量（list[float]），失败返回 None。
        """
        if not candidates:
            return None
        if not self.embedding_engine or not self.embedding_engine.enabled:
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

        # fetch vecs (in case caller passed only meta)
        valid_vecs: list[np.ndarray] = []
        valid_ws: list[float] = []
        for i, c in enumerate(candidates):
            try:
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

    async def run_wander(
        self, top_k: int = 5, force_noise: bool = False
    ) -> dict[str, Any]:
        """
        Convenience: get candidates -> mix -> vector search (with min_cosine filter).
        Returns {"seed_ids": [...], "hits": [(bucket_id, sim), ...]}
        hits already respect wander.min_cosine and are sorted desc.
        """
        cands = await self.get_wander_candidates()
        seed_ids = [c["id"] for c in cands]
        if not cands:
            return {"seed_ids": [], "hits": []}

        synth = await self.mix_embeddings(cands, force_noise=force_noise)
        if not synth:
            return {"seed_ids": seed_ids, "hits": []}

        min_cos = float(self.w_cfg.get("min_cosine", 0.55))
        try:
            hits = await self.embedding_engine.search_by_vector(
                synth, top_k=max(top_k, 1), min_cosine=min_cos
            )
        except Exception as e:
            logger.warning(f"search_by_vector in run_wander failed: {e}")
            hits = []

        return {"seed_ids": seed_ids, "hits": hits}
