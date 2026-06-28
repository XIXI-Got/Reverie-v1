# ============================================================
# Module: Cognitive Store (cognitive_store.py)
# 认知管道存储层统一入口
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

import yaml

from cognitive_types import (
    EventLogEntry,
    SummaryCard,
    ImpressionMemory,
    SearchResult,
    EventCategory,
    PerceptionOutput,
    DecisionOutput,
)

from event_store import EventStore
from summary_store import SummaryStore, build_cards_from_slice
from impression_store import ImpressionStore
from decay_manager import DecayManager
from category_manager import categorize_event

logger = logging.getLogger("reverie.cognitive")


def load_cognitive_config(config_path: str | None = None) -> dict:
    """加载认知管道配置文件。"""
    if config_path is None:
        config_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "config.cognitive.yaml",
        )

    cfg = {}
    if os.path.isfile(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
        except Exception as e:
            logger.warning(f"Failed to load cognitive config: {e}, using defaults")

    return cfg


class CognitiveStore:
    """
    认知管道存储层主入口。组合所有子存储模块。

    用法:
        store = CognitiveStore(config)
        await store.initialize()

        # 保存事件
        await store.save_event(entry)

        # 搜索
        events = await store.search_events("user1", "python")
        summaries = await store.search_summaries("user1", "python")
    """

    def __init__(self, config: dict | None = None):
        self.config = config or load_cognitive_config()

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
        logger.info("CognitiveStore: initializing...")
        # SQLite 建表在 EventStore.__init__ 中已完成（通过 schema.sql）
        # 确保目录存在
        for d in [
            self.events.file_dir,
            self.summaries.file_dir,
            self.impressions.file_dir,
        ]:
            os.makedirs(d, exist_ok=True)
        logger.info("CognitiveStore: initialized")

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

    # ── 切片摘要 ─────────────────────────────────────────────

    async def save_summary(self, card: SummaryCard) -> str:
        """保存一张切片摘要卡片。自动计算初始得分。"""
        card.score = self.decay.calculate_score(card)
        return await self.summaries.save_summary(card)

    async def search_summaries(
        self,
        user_id: str,
        query: str,
        category: Optional[EventCategory] = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        """搜索摘要卡片。返回结果已包含衰减得分。"""
        cards = await self.summaries.search_summaries(user_id, query, category, limit)

        # 用衰减得分校准检索排名
        results = []
        for card in cards:
            # 重新计算得分确保时效
            card.score = self.decay.calculate_score(card)
            if card.score >= self.decay.archive_threshold:
                results.append(SearchResult(
                    entry=card,
                    score=card.score,
                    source="summary",
                ))

        # 按 (衰减得分 * 重要性) 排序
        results.sort(key=lambda r: r.score * r.entry.importance if hasattr(r.entry, 'importance') else r.score, reverse=True)
        return results[:limit]

    async def get_summary(self, summary_id: str) -> Optional[SummaryCard]:
        return await self.summaries.get_summary(summary_id)

    async def list_summaries_by_category(
        self,
        user_id: str,
        category: EventCategory,
        limit: int = 50,
        offset: int = 0,
    ) -> list[SummaryCard]:
        return await self.summaries.list_by_category(user_id, category, limit, offset)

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
        logger.info("CognitiveStore: embedding engine attached")

    def set_subjective_time(self, engine) -> None:
        """注入主观时间引擎（用于 personal 类别衰减）。"""
        self.decay.subjective_time = engine
        logger.info("CognitiveStore: subjective time engine attached")

    # ── 对话切片 → 卡片入库 ─────────────────────────────────

    async def ingest_sliced_cards(
        self,
        slice_result: dict,
        user_id: str,
        *,
        created_tick: int | None = None,
        auto_categorize: bool = True,
    ) -> list[str]:
        """
        将 TopicSlicer.slice_chain() 的输出批量写入 SummaryStore。
        
        slice_result: topic_slicer 返回的 dict（需包含 cards 列表）
        返回: 已保存的卡片 ID 列表
        """
        cards = build_cards_from_slice(slice_result, user_id, created_tick)
        saved_ids = []

        for card in cards:
            if auto_categorize and not card.category:
                # 根据 message 内容自动四分类
                category, importance = await categorize_event(
                    card.summary or card.title,
                    use_llm_fallback=self.config.get("category", {}).get("llm_fallback", {}).get("enabled", True),
                    model=self.config.get("category", {}).get("llm_fallback", {}).get("model", "deepseek-chat"),
                    base_url=self.config.get("llm", {}).get("base_url", "https://api.deepseek.com/v1"),
                )
                card.category = category
                card.importance = importance

            cid = await self.save_summary(card)
            saved_ids.append(cid)

        logger.info(f"CognitiveStore: ingested {len(saved_ids)} cards from slice")
        return saved_ids

    # ═══════════════════════════════════════════════════════════
    # 综合查询
    # ═══════════════════════════════════════════════════════════

    async def unified_search(
        self,
        user_id: str,
        query: str,
        *,
        category: Optional[EventCategory] = None,
        limit: int = 10,
        include_events: bool = True,
        include_summaries: bool = True,
    ) -> list[SearchResult]:
        """Unified search: events + summaries, merged and sorted by decay score."""
        all_results: list[SearchResult] = []

        if include_events:
            event_results = await self.search_events(user_id, query, category, limit * 2)
            all_results.extend(event_results)

        if include_summaries:
            summary_results = await self.search_summaries(user_id, query, category, limit * 2)
            all_results.extend(summary_results)

        seen: set[str] = set()
        deduped: list[SearchResult] = []
        for r in all_results:
            eid = r.entry.id if hasattr(r.entry, 'id') else ""
            if eid not in seen:
                seen.add(eid)
                deduped.append(r)

        deduped.sort(key=lambda r: r.score, reverse=True)
        return deduped[:limit]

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

        # Create a lightweight TopicMixer wired to this cognitive_store
        mixer = TopicMixer.__new__(TopicMixer)
        import yaml as _y
        cfg = self.config or {}
        mixer.config = cfg
        mixer.bucket_mgr = None
        mixer.embedding_engine = None
        mixer.cognitive_store = self
        mixer.cognitive_embedding = getattr(self, 'embedding_engine', None)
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
                    cognitive_store=self,
                    cognitive_embedding=self.embedding_engine,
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

    # ── Shared / world memory ──
    async def save_world_memory(self, content: str, tags: list[str] | None = None) -> str:
        """Store a world-level shared memory (user_id='world')."""
        import uuid
        from datetime import datetime
        from cognitive_types import SummaryCard, EventCategory

        card = SummaryCard(
            id=str(uuid.uuid4())[:12],
            user_id="world",
            chain_id="",
            timestamp=datetime.utcnow(),
            title=content[:80],
            summary=content,
            excerpt=content[:120],
            category="personal",
            keywords=tags or [],
        )
        return await self.save_summary(card)

    async def search_world(self, query: str, limit: int = 10) -> list["SearchResult"]:
        """Search world-level shared memories."""
        return await self.search_summaries("world", query, limit=limit)
