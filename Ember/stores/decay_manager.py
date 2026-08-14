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
# 衰减对象：CardStore 卡片 dict 的 score 字段（buckets/cards/*.json）。
# 事件日志不参与衰减，仅用于检索。
# ============================================================

from __future__ import annotations

import math
import asyncio
import logging
from datetime import datetime
from typing import Any, Optional

logger = logging.getLogger("ember.decay")

# CardStore 中文分类 → 衰减公式分类
CATEGORY_MAP: dict[str, str] = {
    "个人记忆": "personal",
    "工作记忆": "work",
    "技术记忆": "technical",
    "技术知识": "technical",  # legacy alias
    "观点讨论": "work",       # legacy alias
    "未分类": "work",  # 保守：归入工作半衰期
}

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


def _parse_timestamp(card: Any) -> datetime:
    """Extract creation time from a CardStore dict."""
    if isinstance(card, dict):
        raw = card.get("created") or card.get("updated") or ""
        if raw:
            try:
                return datetime.fromisoformat(str(raw))
            except ValueError:
                pass
        return datetime.now()
    ts = getattr(card, "timestamp", None)
    return ts if isinstance(ts, datetime) else datetime.now()


def _decay_category(card: Any) -> str:
    """Map card category to decay formula key (personal/technical/opinion/project)."""
    if isinstance(card, dict):
        cn = str(card.get("category") or "未分类").strip()
        if cn in CATEGORY_MAP:
            return CATEGORY_MAP[cn]
        if cn in ("personal", "technical", "opinion", "project"):
            return cn
        return "opinion"
    return str(getattr(card, "category", "personal") or "personal")


def _importance(card: Any) -> float:
    if isinstance(card, dict):
        return max(0.1, float(card.get("importance", 0.5)))
    return max(0.1, float(getattr(card, "importance", 0.5)))


def _created_tick(card: Any) -> int | None:
    if isinstance(card, dict):
        tick = card.get("created_tick")
    else:
        tick = getattr(card, "created_tick", None)
    return int(tick) if tick is not None else None


def _custom_scores(card: Any) -> dict:
    if isinstance(card, dict):
        return dict(card.get("custom_scores") or {})
    return dict(getattr(card, "custom_scores", None) or {})


def _user_id(card: Any) -> str:
    if isinstance(card, dict):
        return ""
    return str(getattr(card, "user_id", "") or "")


class DecayManager:
    """
    四分类衰减引擎。

    用法：
        mgr = DecayManager(config, card_store=card_store)
        await mgr.ensure_started()   # 启动后台周期衰减
        score = mgr.calculate_score(card_dict)
        await mgr.run_cycle()        # 手动触发一轮衰减周期
    """

    def __init__(
        self,
        config: dict,
        card_store=None,
        subjective_time=None,
        impression_store=None,
    ):
        self.impression_store = impression_store
        self._user_decay_cache: dict[str, dict] = {}
        self.card_store = card_store
        self.subjective_time = subjective_time
        self._task: asyncio.Task | None = None
        self._running = False
        self._apply_decay_config(config)

    def _apply_decay_config(self, config: dict) -> None:
        decay_cfg = (config or {}).get("decay", {}) or {}

        # personal — Ebbinghaus
        self.personal_params = {
            **DEFAULT_PERSONAL_PARAMS,
            **(decay_cfg.get("personal", {}) or {}),
        }
        if "lambda" in decay_cfg and "lambda" not in (decay_cfg.get("personal") or {}):
            self.personal_params["lambda"] = decay_cfg.get("lambda", self.personal_params["lambda"])

        # technical — half-life
        tech_cfg = decay_cfg.get("technical", {}) or {}
        self.technical_half_life = float(
            tech_cfg.get("half_life_days", DEFAULT_HALF_LIFE_PARAMS["technical"])
        )

        # opinion — half-life
        op_cfg = decay_cfg.get("opinion", {}) or {}
        self.opinion_half_life = float(
            op_cfg.get("half_life_days", DEFAULT_HALF_LIFE_PARAMS["opinion"])
        )

        # ── domain_mode: per-category decay formula override ──
        dm = decay_cfg.get("domain_mode", {}) or {}
        self.domain_mode_enabled = bool(dm.get("enabled", True))
        self.domain_formulas: dict[str, str] = {}
        self.domain_params: dict[str, dict] = {}
        for k, v in dm.items():
            if k == "enabled":
                continue
            if k.endswith("_decay"):
                cat = k.replace("_decay", "")
                self.domain_formulas[cat] = str(v)
            elif k.endswith("_theta"):
                cat = k.replace("_theta", "")
                self.domain_params.setdefault(cat, {})["theta"] = float(v)
            elif k.endswith("_base"):
                cat = k.replace("_exp_base", "")
                self.domain_params.setdefault(cat, {})["exp_base"] = float(v)
            elif k.endswith("_threshold"):
                cat = k.replace("_review_reclassify_threshold", "")
                self.domain_params.setdefault(cat, {})["reclassify_threshold"] = int(v)

        # ── power_law blend ──
        pl = decay_cfg.get("power_law", {}) or {}
        self.pl_enabled = bool(pl.get("enabled", False))
        self.pl_alpha = float(pl.get("alpha", 0.6))
        self.pl_theta = float(pl.get("theta", 0.65))

        # ── three_state ──
        ts = decay_cfg.get("three_state", {}) or {}
        self.ts_enabled = bool(ts.get("enabled", False))
        self.ts_review_threshold_strong = int(ts.get("review_threshold_strong", 4))
        self.ts_interval_threshold_strong = int(ts.get("interval_threshold_strong", 7))
        self.ts_strong_mult = float(ts.get("strong_multiplier", 0.4))
        self.ts_fuzzy_mult = float(ts.get("fuzzy_multiplier", 1.0))
        self.ts_weak_mult = float(ts.get("weak_multiplier", 2.5))

        # ── multi_exposure / SRS ──
        me = decay_cfg.get("multi_exposure", {}) or {}
        self.me_enabled = bool(me.get("enabled", False))
        self.me_stability_gain = float(me.get("stability_gain", 0.15))
        self.me_max_interval = float(me.get("max_interval_days", 60))

        # 全局
        self.check_interval_hours = float(decay_cfg.get("check_interval_hours", 24))
        self.archive_threshold = float(decay_cfg.get("archive_threshold", 0.1))

    def reload_params(self, config: dict) -> None:
        """Hot-reload curve params; keep the running 24h task on this instance."""
        old_lambda = (self.personal_params or {}).get("lambda")
        self._apply_decay_config(config)
        logger.info(
            "DecayManager params reloaded personal.lambda %s -> %s (loop running=%s)",
            old_lambda, self.personal_params.get("lambda"), self._running,
        )

    # ── 时间计算 ─────────────────────────────────────────────

    def _days_since(self, card: Any) -> float:
        """计算卡片从创建到现在的天数。支持主观时间覆盖。"""
        wall_days = max(0.0, (datetime.now() - _parse_timestamp(card)).total_seconds() / 86400)

        if (
            self.personal_params.get("subjective_time", False)
            and self.subjective_time
            and _created_tick(card) is not None
        ):
            try:
                sub_days = self.subjective_time.days_since_tick(_created_tick(card))
                if sub_days is not None:
                    return max(0.0, sub_days)
            except Exception:
                pass

        return wall_days

    # ── Ebbinghaus 得分计算（personal）───────────────────────

    def _ebbinghaus_score(self, card: Any) -> float:
        """
        personal 类别的 Ebbinghaus 衰减得分。

        公式：score = importance × activation_count^0.3 × e^(-λ × days) × combined_weight
        短期（≤3天）：time 占 70%，emotion 占 30%
        长期（>3天）：emotion 占 70%，time 占 30%
        """
        p = self.personal_params

        days = self._days_since(card)
        importance = _importance(card)

        emotion_weight = p["emotion_base"]

        hours = days * 24.0
        time_weight = 1.0 + 1.0 * math.exp(-hours / p["freshness_half_life_hours"])

        if days <= p["short_term_cutoff_days"]:
            combined_weight = time_weight * p["short_term_time_ratio"] + emotion_weight * (1 - p["short_term_time_ratio"])
        else:
            combined_weight = emotion_weight * p["long_term_emotion_ratio"] + time_weight * (1 - p["long_term_emotion_ratio"])

        base_score = importance * math.exp(-p["lambda"] * days) * combined_weight

        return round(max(0.0, base_score), 4)

    # ── 半衰期得分计算（technical / opinion）─────────────────

    def _half_life_score(self, card: Any, half_life_days: float) -> float:
        """指数半衰期衰减：score = importance × 0.5^(days / half_life)"""
        days = self._days_since(card)
        importance = _importance(card)

        score = importance * math.pow(0.5, days / half_life_days)
        return round(max(0.0, score), 4)

    # ── 统一入口 ─────────────────────────────────────────────

    def calculate_score(self, card: Any) -> float:
        """
        根据分类计算当前衰减得分。

        personal  → Ebbinghaus
        technical → 半衰期 60 天
        opinion   → 半衰期 15 天
        project   → 1.0（不衰减）

        Accepts CardStore card dicts.
        """
        if isinstance(card, dict) and card.get("pinned"):
            return max(0.8, float(card.get("importance") or 0.8))

        category = _decay_category(card)

        if self.domain_mode_enabled and self.domain_formulas:
            formula = self.domain_formulas.get(category, "")
            if formula:
                return self._score_by_domain(card, category)

        if category == "project":
            raw = 1.0
        elif category == "personal":
            raw = self._ebbinghaus_score(card)
        elif category == "technical":
            raw = self._half_life_score(card, self.technical_half_life)
        elif category == "opinion":
            raw = self._half_life_score(card, self.opinion_half_life)
        else:
            raw = self._ebbinghaus_score(card)

        if self.pl_enabled:
            days = self._days_since(card)
            pl_score = max(0.0, 1.0 - self.pl_alpha * (days ** self.pl_theta))
            raw = self.pl_alpha * raw + (1 - self.pl_alpha) * pl_score

        if self.ts_enabled:
            raw = self._apply_three_state(card, raw)

        if self.me_enabled:
            raw = self._apply_srs_boost(card, raw)

        uid = _user_id(card)
        if self.impression_store and uid:
            raw = self._apply_user_decay_prefs(uid, category, raw)

        return round(max(0.0, raw), 4)

    # ── Domain mode: per-category formula dispatch ─────────────

    def _score_by_domain(self, card: Any, category: str) -> float:
        """Route decay calculation through domain_mode formula config."""
        formula = self.domain_formulas.get(category, "")
        importance = _importance(card)
        if formula == "power_law":
            days = self._days_since(card)
            theta = self.domain_params.get(category, {}).get("theta", 1.341)
            return round(max(0.0, importance * (1.0 + days) ** (-theta)), 4)
        elif formula == "time_weighted":
            return self._ebbinghaus_score(card)
        elif formula == "exponential":
            base = self.domain_params.get(category, {}).get("exp_base", 0.941)
            days = self._days_since(card)
            return round(max(0.0, importance * (base ** days)), 4)
        elif formula == "blended":
            ebb = self._ebbinghaus_score(card)
            days = self._days_since(card)
            exp = max(0.0, importance * (0.941 ** days))
            return round((ebb + exp) / 2, 4)
        else:
            return self._ebbinghaus_score(card)

    # ── Three-state multiplier ─────────────────────────────────

    def _apply_three_state(self, card: Any, score: float) -> float:
        """Three-state classification: strong/fuzzy/weak memory multiplier."""
        days = self._days_since(card)
        review_count = int(_custom_scores(card).get("review_count", 0))
        interval_days = days

        if review_count >= self.ts_review_threshold_strong and interval_days <= self.ts_interval_threshold_strong:
            mult = self.ts_strong_mult
        elif review_count >= 1:
            mult = self.ts_fuzzy_mult
        else:
            mult = self.ts_weak_mult

        return score * mult

    # ── SRS stability boost ────────────────────────────────────

    def _apply_srs_boost(self, card: Any, score: float) -> float:
        """Spaced-repetition stability gain."""
        review_count = int(_custom_scores(card).get("review_count", 0))
        if review_count <= 0:
            return score
        stability = min(1.0, review_count * self.me_stability_gain)
        interval_penalty = max(0.0, 1.0 - self._days_since(card) / self.me_max_interval)
        return score * (1.0 + stability * interval_penalty * 0.5)

    # ── User-personalized decay preferences ────────────────────

    async def _load_user_decay_prefs(self, user_id: str) -> dict:
        """Lazy-load user decay preferences from ImpressionStore."""
        if user_id in self._user_decay_cache:
            return self._user_decay_cache[user_id]
        if not self.impression_store:
            return {}
        try:
            impression = await self.impression_store.get_impression(user_id)
            if impression and impression.confidence_scores:
                prefs = impression.confidence_scores.get("decay_preferences", {})
                self._user_decay_cache[user_id] = prefs or {}
                return prefs or {}
        except Exception:
            pass
        return {}

    def _apply_user_decay_prefs(self, user_id: str, category: str, score: float) -> float:
        """Apply per-user decay rate preferences (sync wrapper)."""
        prefs = self._user_decay_cache.get(user_id, {})
        if not prefs:
            return score
        cat_key = f"{category}_decay_rate"
        user_rate = float(prefs.get(cat_key, 1.0))
        return score * user_rate

    # ── 衰减周期 ─────────────────────────────────────────────

    async def run_cycle(self) -> dict:
        """
        执行一轮衰减：扫描 CardStore 全部卡片，更新 score 字段。

        返回 stats: {"checked": N, "scored": N, "below_threshold": N}
        """
        if not self.card_store:
            logger.warning("DecayManager: no card_store attached, skipping cycle")
            return {"checked": 0, "scored": 0, "below_threshold": 0}

        checked = 0
        scored = 0
        below = 0

        try:
            all_cards = await asyncio.to_thread(self.card_store.list_all)
        except Exception as e:
            logger.error(f"DecayManager: card_store.list_all failed: {e}")
            return {"checked": 0, "scored": 0, "below_threshold": 0, "error": str(e)}

        for card in all_cards:
            cid = card.get("id")
            if not cid:
                continue

            checked += 1
            try:
                new_score = self.calculate_score(card)
                old_score = float(card.get("score", 1.0))
                if abs(new_score - old_score) > 0.001:
                    card["score"] = new_score
                    await asyncio.to_thread(self.card_store.save, card)
                    scored += 1

                if new_score < self.archive_threshold:
                    below += 1

            except Exception as e:
                logger.warning(f"DecayManager: score update failed for {cid}: {e}")
                continue

        result = {
            "checked": checked,
            "scored": scored,
            "below_threshold": below,
        }
        logger.info(f"DecayManager: card decay cycle complete: {result}")
        return result

    # ── 后台调度 ─────────────────────────────────────────────

    async def ensure_started(self) -> None:
        """Ensure the card decay loop is running (lazy init on first call)."""
        if not self._running:
            await self.start()

    async def start(self) -> None:
        """启动后台周期衰减循环。"""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._background_loop())
        logger.info(
            f"DecayManager: card decay loop started, interval={self.check_interval_hours}h"
        )

    async def stop(self) -> None:
        """停止后台循环。"""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("DecayManager: card decay loop stopped")

    async def _background_loop(self) -> None:
        """后台循环：等 → 衰减 → 等 → 重复。"""
        while self._running:
            try:
                await self.run_cycle()
            except Exception as e:
                logger.error(f"DecayManager: card decay cycle error: {e}")
            try:
                await asyncio.sleep(self.check_interval_hours * 3600)
            except asyncio.CancelledError:
                break
