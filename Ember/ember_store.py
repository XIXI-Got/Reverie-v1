# ============================================================
# Module: Cognitive Store (ember_store.py)
# Ember 管道存储层统一入口
#
# 整合 EventStore + SummaryStore + ImpressionStore + DecayManager，
# 实现架构文档 §2.4 的 MemoryStore 接口。
#
# 对外暴露的方法（与 TS 接口对齐）：
#   saveEvent()       — 保存事件日志
#   getRecentEvents() — 获取最近事件
#   searchEvents()    — 搜索事件
#   saveSummary()     — 保存切片摘要卡片
#   searchSummaries() — 搜索摘要卡片
#   getImpression()   — 获取用户画像
#   updateImpression()— 更新用户画像
#
# 内部衔接：
#   - topic_slicer 输出 → build_cards_from_slice() → saveSummary()
#   - decay_manager 周期计算 → 更新卡片 score
#   - embedding_engine 保留，开关控制
# ============================================================

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Optional

from ember_types import (
    EventLogEntry,
    ImpressionMemory,
    SearchResult,
    EventCategory,
    PerceptionOutput,
    DecisionOutput,
)

from event_store import EventStore
from summary_store import SummaryStore
from impression_store import ImpressionStore
from decay_manager import DecayManager
from category_manager import categorize_event

logger = logging.getLogger("ember.cognitive")


class EmberStore:
    """
    Ember 管道存储层主入口。组合所有子存储模块。

    用法:
        store = EmberStore(config)
        await store.initialize()

        # 保存事件
        await store.save_event(entry)

        # 搜索
        events = await store.search_events("user1", "python")
    """

    def __init__(self, config: dict):
        self.config = config

        self.events = EventStore(self.config)
        self.summaries = SummaryStore(self.config)
        self.impressions = ImpressionStore(self.config)

        # 衰减管理器（延迟绑定 summary_store）
        self.decay = DecayManager(
            self.config,
            summary_store=self.summaries,
        )
        self.decay.summary_store = self.summaries

        # embedding 引擎（外部注入，保留原模块）
        self.embedding_engine = None

        # LLM 配置（缓存）
        self.llm_cfg = self.config.get("llm", {})

    async def initialize(self) -> None:
        """初始化存储层。创建目录、建表。"""
        logger.info("EmberStore: initializing...")
        # SQLite 建表在 EventStore.__init__ 中已完成（通过 schema.sql）
        # 确保目录存在
        for d in [
            self.events.file_dir,
            self.summaries.file_dir,
            self.impressions.file_dir,
        ]:
            os.makedirs(d, exist_ok=True)
        logger.info("EmberStore: initialized")

    # ═══════════════════════════════════════════════════════════
    # MemoryStore 接口实现
    # ═══════════════════════════════════════════════════════════

    # ── 事件日志 ─────────────────────────────────────────────

    async def save_event(self, entry: EventLogEntry) -> str:
        """保存一条事件日志。自动分类（如果未指定）。"""
        if not entry.category or entry.category not in ("personal", "technical", "opinion", "project"):
            category, importance = await categorize_event(
                entry.message,
                entry.perception,
                use_llm_fallback=self.config.get("category", {}).get("llm_fallback", {}).get("enabled", True),
                model=self.config.get("category", {}).get("llm_fallback", {}).get("model", "deepseek-chat"),
                base_url=self.config.get("llm", {}).get("base_url", "https://api.deepseek.com/v1"),
            )
            entry.category = category
            entry.importance = importance

        return await self.events.save_event(entry)

    async def get_recent_events(self, user_id: str, limit: int = 5) -> list[EventLogEntry]:
        """获取用户最近 N 条事件。"""
        return await self.events.get_recent_events(user_id, limit)

    async def search_events(
        self,
        user_id: str,
        query: str,
        category: Optional[EventCategory] = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        """搜索事件并包装为 SearchResult。"""
        entries = await self.events.search_events(user_id, query, category, limit)
        return [
            SearchResult(entry=e, score=e.importance, source="event")
            for e in entries
        ]

    # ── 印象记忆 ─────────────────────────────────────────────

    async def get_impression(self, user_id: str) -> Optional[ImpressionMemory]:
        return await self.impressions.get_impression(user_id)

    async def update_impression(self, user_id: str, data: dict) -> ImpressionMemory:
        return await self.impressions.update_impression(user_id, data)

    async def profile_summary(self, user_id: str) -> dict:
        return await self.impressions.profile_summary(user_id)

    # ═══════════════════════════════════════════════════════════
    # 与外部模块的衔接
    # ═══════════════════════════════════════════════════════════

    def set_embedding_engine(self, engine) -> None:
        """注入 embedding 引擎（保留原模块，开关控制）。"""
        self.embedding_engine = engine
        logger.info("EmberStore: embedding engine attached")

    def set_subjective_time(self, engine) -> None:
        """注入主观时间引擎（用于 personal 类别衰减）。"""
        self.decay.subjective_time = engine
        logger.info("EmberStore: subjective time engine attached")

    # ═══════════════════════════════════════════════════════════
    # Wander / Spreading 联合入口 (Phase 3.3)
    # ═══════════════════════════════════════════════════════════

    async def wander_search(
        self,
        user_id: str = "",
        strategy: str = "random",
        context_query: str | None = None,
        top_k: int = 5,
        include_activation: bool = False,
    ) -> dict:
        """
        Unified wander search entry point for any consumer (API, MCP, hooks).

        Args:
            user_id: optional user filter
            strategy: "random" | "context_biased" | "diversity"
            context_query: current conversation context for biased sampling
            top_k: number of results
            include_activation: if True, run spreading activation on wander hits

        Returns dict (serializable) with keys: seeds, hits, [activated].
        Compatible with WanderResult.to_dict() format.
        """
        from topic_mixer import TopicMixer

        # Create a lightweight TopicMixer wired to this ember_store
        mixer = TopicMixer.__new__(TopicMixer)
        import yaml as _y
        cfg = self.config or {}
        mixer.config = cfg
        mixer.bucket_mgr = None
        mixer.embedding_engine = None
        mixer.ember_store = self
        mixer.ember_embedding = getattr(self, 'embedding_engine', None)
        mixer.w_cfg = cfg.get("wander", {}) or {}

        # Run wander
        res = await mixer.run_wander(
            top_k=top_k,
            strategy=strategy,
            context_query=context_query,
        )

        output = res.to_dict()

        # Optionally run spreading activation on the hits
        if include_activation and res.hits and self.embedding_engine:
            try:
                import spreading_activation as sa
                seed_ids = [h.item_id for h in res.hits[:10]]
                act_res = await sa.activate(
                    seed_ids, cfg, None, None,
                    ember_store=self,
                    ember_embedding=self.embedding_engine,
                )
                output["activation"] = act_res.to_dict()
            except Exception:
                pass

        return output

    # ═══════════════════════════════════════════════════════════
    # 统计
    # ═══════════════════════════════════════════════════════════

    async def stats(self, user_id: str) -> dict:
        """获取用户存储统计。"""
        event_cats = await self.events.list_categories(user_id)
        summary_stats = await self.summaries.stats(user_id)
        impression = await self.impressions.get_impression(user_id)

        return {
            "user_id": user_id,
            "events": {
                "total": sum(event_cats.values()),
                "by_category": event_cats,
            },
            "summaries": summary_stats,
            "has_impression": impression is not None,
            "last_impression_update": impression.last_updated.isoformat() if impression else None,
        }

    # ── Emotional continuity: store & retrieve emotional state vectors ──
    async def store_emotion(
        self,
        summary_id: str,
        emotional_state: "EmotionalState",
    ) -> bool:
        """Store emotional vector for a summary card (item_type=event, prefix=feeling)."""
        if not self.embedding_engine:
            return False
        eid = f"feeling:{summary_id}"
        text = json.dumps(emotional_state.to_dict(), ensure_ascii=False)
        return await self.embedding_engine.generate_and_store(eid, "event", text)

    async def search_by_emotion(
        self,
        emotional_state: "EmotionalState",
        top_k: int = 10,
        min_similarity: float = 0.5,
    ) -> list[tuple[str, float]]:
        """Find summaries with similar emotional profiles."""
        if not self.embedding_engine or not self.embedding_engine.enabled:
            return []
        vec_text = json.dumps(emotional_state.to_dict(), ensure_ascii=False)
        hits = await self.embedding_engine.search_by_text(
            vec_text,
            top_k=top_k,
            min_cosine=min_similarity,
            item_type="event",
        )
        return [(item_id.replace("feeling:", ""), sim) for item_id, _itype, sim in hits]
