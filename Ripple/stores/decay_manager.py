# ============================================================
# Module: Decay Manager (decay_manager.py)
# 四分类差异化衰减引擎
#
# personal  — 延续 Ebbinghaus 遗忘曲线（保留原 decay_engine 逻辑）
#             公式：Score = importance * e^(-λ×days) * emotion_weight
#             支持主观时间 + 自适应 λ
# technical — 半衰期 60 天
# opinion   — 半衰期 15 天
# project   — 不衰减
#
# 衰减对象：SummaryCard（切片卡片）.score 字段。
# 事件日志不参与衰减，仅用于检索。
# ============================================================

from __future__ import annotations

import math
import asyncio
import json
import logging
import os
from datetime import datetime
from typing import Optional

from ripple_types import SummaryCard, EventCategory

logger = logging.getLogger("ripple.decay")

# ── Ebbinghaus 公式参数 ─────────────────────────────────────

DEFAULT_PERSONAL_PARAMS = {
    "lambda": 0.05,
    "activation_power": 0.3,
    "short_term_cutoff_days": 3.0,
    "short_term_time_ratio": 0.7,
    "long_term_emotion_ratio": 0.7,
    "freshness_half_life_hours": 36.0,
    "resolved_penalty": 0.05,
    "digested_penalty": 0.02,
    "urgency_arousal_threshold": 0.7,
    "urgency_multiplier": 1.5,
    "emotion_base": 1.0,
    "arousal_boost": 0.8,
    "subjective_time": True,
}

DEFAULT_HALF_LIFE_PARAMS = {
    "technical": 60,
    "opinion": 15,
}


class DecayManager:
    """
    四分类衰减引擎。

    用法：
        mgr = DecayManager(config)
        await mgr.start()          # 启动后台周期衰减
        score = mgr.calculate_score(card)  # 手动计算单张卡片得分
        await mgr.run_cycle()      # 手动触发一轮衰减周期
    """

    def __init__(self, config: dict, summary_store=None, subjective_time=None):
        decay_cfg = config.get("decay", {})

        # personal — Ebbinghaus
        self.personal_params = {
            **DEFAULT_PERSONAL_PARAMS,
            **decay_cfg.get("personal", {}),
        }

        # technical — half-life
        tech_cfg = decay_cfg.get("technical", {})
        self.technical_half_life = float(
            tech_cfg.get("half_life_days", DEFAULT_HALF_LIFE_PARAMS["technical"])
        )

        # opinion — half-life
        op_cfg = decay_cfg.get("opinion", {})
        self.opinion_half_life = float(
            op_cfg.get("half_life_days", DEFAULT_HALF_LIFE_PARAMS["opinion"])
        )

        # 全局
        self.check_interval_hours = float(decay_cfg.get("check_interval_hours", 24))
        self.archive_threshold = float(decay_cfg.get("archive_threshold", 0.1))

        self.summary_store = summary_store
        self.subjective_time = subjective_time

        self._task: asyncio.Task | None = None
        self._running = False

    # ── 时间计算 ─────────────────────────────────────────────

    def _days_since(self, card: SummaryCard) -> float:
        """计算卡片从创建到现在的天数。支持主观时间覆盖。"""
        # 墙钟天数
        wall_days = max(0.0, (datetime.now() - card.timestamp).total_seconds() / 86400)

        # 主观时间覆盖（仅 personal 且启用时）
        if (
            self.personal_params.get("subjective_time", False)
            and self.subjective_time
            and card.created_tick is not None
        ):
            try:
                sub_days = self.subjective_time.days_since_tick(card.created_tick)
                if sub_days is not None:
                    return max(0.0, sub_days)
            except Exception:
                pass

        return wall_days

    # ── Ebbinghaus 得分计算（personal）───────────────────────

    def _ebbinghaus_score(self, card: SummaryCard) -> float:
        """
        personal 类别的 Ebbinghaus 衰减得分。

        公式：score = importance × activation_count^0.3 × e^(-λ × days) × combined_weight
        短期（≤3天）：time 占 70%，emotion 占 30%
        长期（>3天）：emotion 占 70%，time 占 30%
        """
        p = self.personal_params

        days = self._days_since(card)
        importance = max(0.1, card.importance)

        # 情绪权重（从卡片自带信息估算；无 emotion 数据则用默认值）
        emotion_weight = p["emotion_base"]  # 默认 1.0

        # 时间权重（新鲜度加成）
        hours = days * 24.0
        time_weight = 1.0 + 1.0 * math.exp(-hours / p["freshness_half_life_hours"])

        # 短期 vs 长期权重分配
        if days <= p["short_term_cutoff_days"]:
            combined_weight = time_weight * p["short_term_time_ratio"] + emotion_weight * (1 - p["short_term_time_ratio"])
        else:
            combined_weight = emotion_weight * p["long_term_emotion_ratio"] + time_weight * (1 - p["long_term_emotion_ratio"])

        # 基础分
        base_score = importance * math.exp(-p["lambda"] * days) * combined_weight

        return round(max(0.0, base_score), 4)

    # ── 半衰期得分计算（technical / opinion）─────────────────

    def _half_life_score(self, card: SummaryCard, half_life_days: float) -> float:
        """
        指数半衰期衰减：score = importance × 0.5^(days / half_life)
        """
        days = self._days_since(card)
        importance = max(0.1, card.importance)

        score = importance * math.pow(0.5, days / half_life_days)
        return round(max(0.0, score), 4)

    # ── 统一入口 ─────────────────────────────────────────────

    def calculate_score(self, card: SummaryCard) -> float:
        """
        根据分类计算当前衰减得分。

        personal  → Ebbinghaus
        technical → 半衰期 60 天
        opinion   → 半衰期 15 天
        project   → 1.0（不衰减）
        """
        category: EventCategory = card.category

        if category == "project":
            return 1.0
        elif category == "personal":
            return self._ebbinghaus_score(card)
        elif category == "technical":
            return self._half_life_score(card, self.technical_half_life)
        elif category == "opinion":
            return self._half_life_score(card, self.opinion_half_life)
        else:
            return self._ebbinghaus_score(card)  # fallback

    # ── 衰减周期 ─────────────────────────────────────────────

    async def run_cycle(self) -> dict:
        """
        执行一轮衰减：扫描所有 SummaryCard，更新 score 字段。

        返回 stats: {"checked": N, "scored": N, "below_threshold": N}
        """
        if not self.summary_store:
            logger.warning("DecayManager: no summary_store attached, skipping cycle")
            return {"checked": 0, "scored": 0, "below_threshold": 0}

        checked = 0
        scored = 0
        below = 0

        # 扫描所有卡片（这里简化：逐张读取。大规模场景应分页。）
        try:
            all_ids = await self._list_all_summary_ids()
        except Exception as e:
            logger.error(f"DecayManager: list_all_summary_ids failed: {e}")
            return {"checked": 0, "scored": 0, "below_threshold": 0, "error": str(e)}

        for sid in all_ids:
            card = await self.summary_store.get_summary(sid)
            if not card:
                continue

            checked += 1
            try:
                new_score = self.calculate_score(card)
                if abs(new_score - card.score) > 0.001:  # 有变化才更新
                    card.score = new_score
                    await self.summary_store.save_summary(card)
                    scored += 1

                if new_score < self.archive_threshold:
                    below += 1

            except Exception as e:
                logger.warning(f"DecayManager: score update failed for {sid}: {e}")
                continue

        result = {
            "checked": checked,
            "scored": scored,
            "below_threshold": below,
        }
        logger.info(f"DecayManager: cycle complete: {result}")
        return result

    async def _list_all_summary_ids(self) -> list[str]:
        """获取所有卡片 ID 列表。"""
        if self.summary_store is None:
            return []
        import sqlite3
        conn = sqlite3.connect(self.summary_store.db_path)
        try:
            rows = conn.execute("SELECT summary_id FROM summaries").fetchall()
            return [r[0] for r in rows]
        finally:
            conn.close()

    # ── 后台调度 ─────────────────────────────────────────────

    async def start(self) -> None:
        """启动后台周期衰减循环。"""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._background_loop())
        logger.info(f"DecayManager: started, interval={self.check_interval_hours}h")

    async def stop(self) -> None:
        """停止后台循环。"""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("DecayManager: stopped")

    async def _background_loop(self) -> None:
        """后台循环：等 → 衰减 → 等 → 重复。"""
        while self._running:
            try:
                await self.run_cycle()
            except Exception as e:
                logger.error(f"DecayManager: background cycle error: {e}")
            try:
                await asyncio.sleep(self.check_interval_hours * 3600)
            except asyncio.CancelledError:
                break
