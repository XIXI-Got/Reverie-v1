# ============================================================
# Module: Sleep Engine (sleep.py) — Phase 5
# 模块：睡眠引擎（记忆聚类与意外连接发现）
#
# Pure vector / numpy operations on embeddings.db + bucket metadata.
# NO LLM API calls at any point (by design and by construction).
# Uses simple threshold nearest-neighbor clustering (union-find + cosine)
# to group similar memories, then discovers high-similarity pairs that sit
# in different clusters — these are "surprising but related" connections.
# Writes are append-only + idempotent via BucketManager.append_relations.
#
# Intended for background / idle-time or explicit user-triggered runs.
# Exposed as the sleep() MCP tool (with dry_run safety valve).
# ============================================================

import asyncio
import logging
from typing import Any
from collections import defaultdict

import numpy as np
import sqlite3

from bucket_manager import BucketManager
from embedding_engine import EmbeddingEngine
from utils import is_news_domain

logger = logging.getLogger("reverie.sleep")


class SleepEngine:
    """
    Phase 5: Background memory consolidation via vector clustering.
    睡眠模式：纯向量聚类 + 跨簇意外连接发现 + 幂等追加 relations。

    设计承诺（最重要）：
    - 全程零 LLM 调用（只读 embeddings.db + 桶元数据，只写 relations 字段）
    - 所有异常路径静默保护（logger.warning + 返回安全空结果）
    - 写入严格幂等（同一对 ID 永远不会重复出现在 relations 里）
    """

    def __init__(self, config: dict, bucket_mgr: BucketManager, embedding_engine: EmbeddingEngine):
        self.config = config or {}
        self.bucket_mgr = bucket_mgr
        self.embedding_engine = embedding_engine
        self.s_cfg: dict[str, Any] = self.config.get("sleep", {}) or {}

    # ---------------------------------------------------------
    # Internal: small cosine (numpy) — keeps module self-contained
    # ---------------------------------------------------------
    @staticmethod
    def _cosine(a: np.ndarray, b: np.ndarray) -> float:
        """Single-pair cosine similarity (edge cases / tests)."""
        na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
        if na < 1e-12 or nb < 1e-12:
            return 0.0
        return float(np.dot(a, b) / (na * nb))

    @staticmethod
    def _pairwise_cosine_sim(vecs_list: list[np.ndarray]) -> np.ndarray:
        """L2-normalized pairwise cosine similarity matrix (n × n)."""
        if not vecs_list:
            return np.zeros((0, 0))
        mat = np.stack(vecs_list, axis=0)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms = np.maximum(norms, 1e-12)
        mat_norm = mat / norms
        return mat_norm @ mat_norm.T

    # ---------------------------------------------------------
    # Core: cluster_memories
    # ---------------------------------------------------------
    async def cluster_memories(self) -> list[list[str]]:
        """
        从 embeddings.db 读取所有有效 embedding：
          - 排除 resolved=True
          - 排除 type="feel"
          - 排除 chunk 的子块（chunk_index > 0）
          - 排除 domain 含 "news" 的外部知识（Phase 6）
        用余弦阈值做轻量近邻聚类（无需预设 K）。
        返回若干 cluster，每个 cluster 是成员 bucket_id 列表（已按 size 降序）。
        任何异常返回 []（安全）。
        """
        if not self.embedding_engine or not self.embedding_engine.enabled:
            return []

        cluster_threshold = float(self.s_cfg.get("cluster_threshold", 0.75))
        min_cluster_size = int(self.s_cfg.get("min_cluster_size", 2))

        # 1. 取所有有向量的 id
        try:
            conn = sqlite3.connect(self.embedding_engine.db_path)
            emb_rows = conn.execute("SELECT bucket_id, embedding FROM embeddings").fetchall()
            conn.close()
        except Exception as e:
            logger.warning(f"Failed to read embeddings.db for sleep clustering: {e}")
            return []

        if not emb_rows:
            return []

        # 2. 取元数据做过滤
        try:
            all_buckets = await self.bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            logger.warning(f"list_all failed in cluster_memories: {e}")
            return []

        meta_map = {b["id"]: b.get("metadata", {}) or {} for b in all_buckets}

        # 3. 过滤 + 加载向量到内存（numpy）
        valid_ids: list[str] = []
        vecs: dict[str, np.ndarray] = {}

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
                continue  # Phase 6: external news/knowledge excluded from sleep clustering

            try:
                v = np.asarray(__import__("json").loads(emb_json), dtype=float)
                if len(v) > 0:
                    vecs[bid] = v
                    valid_ids.append(bid)
            except Exception:
                continue

        n = len(valid_ids)
        if n < 2:
            return []

        # 4. 阈值近邻聚类（union-find）
        parent = {bid: bid for bid in valid_ids}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]  # path compression
                x = parent[x]
            return x

        def union(x: str, y: str) -> None:
            px, py = find(x), find(y)
            if px != py:
                parent[px] = py

        sim = self._pairwise_cosine_sim([vecs[bid] for bid in valid_ids])
        i_idx, j_idx = np.where(np.triu(sim, k=1) >= cluster_threshold)
        for i, j in zip(i_idx, j_idx):
            union(valid_ids[i], valid_ids[j])

        # 5. 收集连通分量 + 过滤最小尺寸
        groups: dict[str, list[str]] = defaultdict(list)
        for bid in valid_ids:
            groups[find(bid)].append(bid)

        clusters = [g for g in groups.values() if len(g) >= min_cluster_size]
        # 排序：大簇在前，便于观察
        clusters.sort(key=len, reverse=True)
        return clusters

    # ---------------------------------------------------------
    # Core: find_new_connections (cross-cluster high sim)
    # ---------------------------------------------------------
    async def find_new_connections(self, clusters: list[list[str]]) -> list[tuple[str, str]]:
        """
        在不同 cluster 之间找出相似度 ≥ cross_cluster_threshold 的记忆对。
        返回 [(id_a, id_b), ...]（a < b 保证唯一性，不含自环）。
        任何异常返回 []。
        """
        if not clusters or len(clusters) < 2:
            return []

        cross_threshold = float(self.s_cfg.get("cross_cluster_threshold", 0.70))

        # 建 cluster 归属 + 加载相关向量
        id_to_cluster: dict[str, int] = {}
        for ci, cl in enumerate(clusters):
            for bid in cl:
                id_to_cluster[bid] = ci

        # 需要的所有 id
        all_ids = [bid for cl in clusters for bid in cl]

        # 批量取向量（容错）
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

        # 去重（理论上已去）
        unique_pairs = list(dict.fromkeys(pairs))  # preserve order, remove dups
        return unique_pairs

    # ---------------------------------------------------------
    # Core: write_connections (幂等追加)
    # ---------------------------------------------------------
    async def write_connections(self, pairs: list[tuple[str, str]], dry_run: bool = False) -> int:
        """
        把发现的新连接写回对应 bucket 的 relations 字段（双向）。
        严格走 BucketManager.append_relations（已保证幂等 + utf-8 + 不改激活时间）。
        dry_run=True 时只统计、不真正写入。
        返回本次实际新增的关联数（每个方向计一次）。
        任何异常返回 0（静默）。
        """
        if not pairs:
            return 0

        max_conn = int(self.s_cfg.get("max_connections_per_run", 20))
        limited_pairs = pairs[:max_conn]

        if dry_run:
            # 仍做一次模拟计数（考虑已有 relations 的去重）
            count = 0
            for a, b in limited_pairs:
                # 粗略估算：至少会尝试写入两个方向
                count += 2
            return min(count, max_conn * 2)

        written = 0
        for a, b in limited_pairs:
            # 双向追加（幂等由 BM 保证）
            ok1 = await self.bucket_mgr.append_relations(a, [b])
            ok2 = await self.bucket_mgr.append_relations(b, [a])
            if ok1:
                written += 1
            if ok2:
                written += 1

        return written

    # ---------------------------------------------------------
    # Orchestrator for the MCP tool
    # ---------------------------------------------------------
    async def run_sleep(self, dry_run: bool = False) -> str:
        """
        一站式睡眠流程：
          1. 聚类
          2. 找跨簇高相似对
          3. 写入（或 dry_run 模拟）
        返回给 Claude 的友好摘要。
        失败永远返回空字符串（不阻塞）。
        """
        try:
            clusters = await self.cluster_memories()
            if not clusters:
                return "睡眠模式：当前没有足够的可聚类记忆（需要至少 2 条有效 embedding 且满足过滤条件）。"

            cross_pairs = await self.find_new_connections(clusters)
            newly_written = await self.write_connections(cross_pairs, dry_run=dry_run)

            cluster_sizes = [len(c) for c in clusters]
            summary_lines = [
                "=== 睡眠模式 (Phase 5 记忆整理) ===",
                f"发现 {len(clusters)} 个记忆簇（大小分布: {cluster_sizes}）",
                f"跨簇高相似候选对: {len(cross_pairs)}",
            ]
            if dry_run:
                summary_lines.append(f"[dry_run] 预计可追加 {newly_written} 条新关联（未实际写入）")
            else:
                summary_lines.append(f"实际新增关联: {newly_written} 条（已幂等去重，写入 frontmatter.relations）")

            summary_lines.append("提示：这些是「意外但相关」的连接，可在下次 breath/dream 中自然浮现。")
            return "\n".join(summary_lines)

        except Exception as e:
            logger.warning(f"run_sleep encountered unexpected error (silently ignored): {e}")
            return ""  # 严格静默失败


# ---------------------------------------------------------
# Background scheduler (api.py lifespan)
# ---------------------------------------------------------
async def run_sleep_in_executor(sleep_engine: "SleepEngine", dry_run: bool = False) -> str:
    """Run sleep in a worker thread so clustering does not block the event loop."""
    import asyncio

    loop = asyncio.get_running_loop()

    def _worker() -> str:
        worker_loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(worker_loop)
            return worker_loop.run_until_complete(sleep_engine.run_sleep(dry_run=dry_run))
        finally:
            worker_loop.close()

    return await loop.run_in_executor(None, _worker)


class SleepScheduler:
    """
    Periodic background sleep runs (same semantics as POST /api/sleep).
    Enabled via config sleep.auto_run.
    """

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
        logger.info(
            f"Sleep scheduler started, interval: {self.interval_hours}h, "
            f"dry_run={self.dry_run}"
        )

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
        import asyncio

        if self.run_on_startup:
            try:
                await asyncio.sleep(self.startup_delay_seconds)
                if not self._running:
                    return
                result = await run_sleep_in_executor(self.sleep_engine, self.dry_run)
                logger.info(f"Startup sleep cycle: {(result or '')[:300]}")
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.warning(f"Startup sleep cycle failed: {e}")

        while self._running:
            try:
                await asyncio.sleep(self.interval_hours * 3600)
            except asyncio.CancelledError:
                break
            if not self._running:
                break
            try:
                result = await run_sleep_in_executor(self.sleep_engine, self.dry_run)
                logger.info(f"Scheduled sleep cycle: {(result or '')[:300]}")
            except Exception as e:
                logger.warning(f"Scheduled sleep cycle failed: {e}")
