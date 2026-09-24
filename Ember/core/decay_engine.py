# ============================================================
# Module: Memory Decay Engine (decay_engine.py)
# 模块：记忆衰减引擎
#
# Simulates human forgetting curve; auto-decays inactive memories and archives them.
# 模拟人类遗忘曲线，自动衰减不活跃记忆并归档。
#
# Core formula (improved Ebbinghaus + emotion coordinates):
# 核心公式（改进版艾宾浩斯遗忘曲线 + 情感坐标）：
#   Score = Importance × (activation_count^0.3) × e^(-λ×days) × emotion_weight
#
# Emotion weight (continuous coordinate, not discrete labels):
# 情感权重（基于连续坐标而非离散列举）：
#   emotion_weight = base + (arousal × arousal_boost)
#   Higher arousal → higher emotion weight → slower decay
#   唤醒度越高 → 情感权重越大 → 记忆衰减越慢
#
# Origin: Adapted from P0luz's Ombre-Brain (github.com/P0luz/ombre-brain)
# 来源：改编自 P0luz 的 Ombre-Brain 项目
#
# Reverie v2: Adaptive Lambda (自适应遗忘率)
#   effective_λ = base_λ × domain × engagement × richness
#   Three factors replace single global constant → personalized forgetting curve.
#   三因子自适应λ取代单一全局常数 → 个性化遗忘曲线。
#
# Depended on by: server.py
# 被谁依赖：server.py
# ============================================================

import math
import asyncio
import json
import logging
import os
from datetime import datetime
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from bucket_manager import BucketManager
    from dedup_engine import DedupEngine
    from subjective_time import SubjectiveTimeEngine

logger = logging.getLogger("ember.decay")

# ── Adaptive Lambda: domain multipliers ────────────────────
# domain → λ multiplier mapping (config can override)
_DEFAULT_DOMAIN_MULTIPLIERS: dict[str, float] = {
    "news": 3.0,
    "个人记忆": 1.0,
    "工作记忆": 0.8,
    "技术记忆": 0.4,
    "技术知识": 0.4,  # legacy
    "观点讨论": 0.8,  # legacy
    "未分类": 1.0,
}

# ── Engagement stats tracking ──────────────────────────────
ENGAGEMENT_STATS_FILE = ".engagement_stats.json"


class DecayEngine:
    """
    Memory decay engine — periodically scans all dynamic buckets,
    calculates decay scores, auto-archives low-activity buckets
    to simulate natural forgetting.
    记忆衰减引擎 —— 定期扫描所有动态桶，
    计算衰减得分，将低活跃桶自动归档，模拟自然遗忘。
    """

    def __init__(
        self,
        config: dict,
        bucket_mgr: "BucketManager",
        subjective_time: Optional["SubjectiveTimeEngine"] = None,
        dedup_engine: Optional["DedupEngine"] = None,
    ):
        self.bucket_mgr = bucket_mgr
        self.dedup_engine = dedup_engine
        self.subjective_time = subjective_time

        # Engagement tracking
        self.engagement_stats: dict[str, dict] = {}
        self._engagement_dirty = False
        self._engagement_lock = asyncio.Lock()

        # --- Background task control / 后台任务控制 ---
        self._task: asyncio.Task | None = None
        self._running = False
        self._apply_decay_config(config)

    def _apply_decay_config(self, config: dict) -> None:
        """Copy curve params from config onto this live instance."""
        decay_cfg = (config or {}).get("decay", {}) or {}
        self.decay_lambda = decay_cfg.get("lambda", 0.05)
        self.threshold = decay_cfg.get("threshold", 0.3)
        self.check_interval = decay_cfg.get("check_interval_hours", 24)
        self.skip_startup = bool(decay_cfg.get("skip_startup_cycle", False))

        emotion_cfg = decay_cfg.get("emotion_weights", {}) or {}
        self.emotion_base = emotion_cfg.get("base", 1.0)
        self.arousal_boost = emotion_cfg.get("arousal_boost", 0.8)

        self.domain_overrides = decay_cfg.get("domain_overrides", {}) or {}

        ad_cfg = decay_cfg.get("adaptive", {}) or {}
        self.adaptive_enabled = bool(ad_cfg.get("enabled", True))
        self.base_domain_multipliers: dict[str, float] = {
            **_DEFAULT_DOMAIN_MULTIPLIERS,
            **(ad_cfg.get("domain_multipliers") or {}),
        }
        self.engagement_range: tuple[float, float] = tuple(
            ad_cfg.get("engagement_range", [0.3, 1.5])
        ) or (0.3, 1.5)
        self.engagement_window_days = int(ad_cfg.get("engagement_window_days", 30))
        self.richness_threshold_short = int(ad_cfg.get("richness_threshold_short", 500))
        self.richness_threshold_long = int(ad_cfg.get("richness_threshold_long", 1500))
        self.richness_short_multiplier = float(ad_cfg.get("richness_short_multiplier", 0.8))
        self.richness_long_multiplier = float(ad_cfg.get("richness_long_multiplier", 0.6))

    def reload_params(self, config: dict) -> None:
        """Hot-reload curve params without stopping the 24h archive loop."""
        old_lambda = self.decay_lambda
        self._apply_decay_config(config)
        logger.info(
            "DecayEngine params reloaded lambda %s -> %s (loop running=%s)",
            old_lambda, self.decay_lambda, self._running,
        )

    @property
    def is_running(self) -> bool:
        """Whether the decay engine is running in the background.
        衰减引擎是否正在后台运行。"""
        return self._running

    # ---------------------------------------------------------
    # Core: calculate decay score for a single bucket
    # 核心：计算单个桶的衰减得分
    #
    # Higher score = more vivid memory; below threshold → archive
    # 得分越高 = 记忆越鲜活，低于阈值则归档
    # Permanent buckets never decay / 固化桶永远不衰减
    # ---------------------------------------------------------
    # ---------------------------------------------------------
    # Freshness bonus: continuous exponential decay
    # 新鲜度加成：连续指数衰减
    # bonus = 1.0 + 1.0 × e^(-t/36), t in hours
    # t=0 → 2.0×, t≈25h(半衰) → 1.5×, t≈72h → ≈1.14×, t→∞ → 1.0×
    # ---------------------------------------------------------
    @staticmethod
    def _calc_time_weight(days_since: float) -> float:
        """
        Freshness bonus multiplier: 1.0 + e^(-t/36), t in hours.
        新鲜度加成乘数：刚存入×2.0，~36小时半衰，72小时后趋近×1.0。
        """
        hours = days_since * 24.0
        return 1.0 + 1.0 * math.exp(-hours / 36.0)

    def _get_lambda(self, metadata: dict) -> float:
        """
        Phase 6: return effective decay lambda for this bucket.
        Checks domain_overrides first (e.g. news: 0.15), falls back to global self.decay_lambda.
        """
        if not isinstance(metadata, dict):
            return self.decay_lambda
        doms = metadata.get("domain") or []
        if isinstance(doms, str):
            doms = [doms]
        for d in doms:
            key = str(d).strip().lower()
            if key in self.domain_overrides:
                lam = self.domain_overrides[key].get("lambda")
                if lam is not None:
                    try:
                        return float(lam)
                    except (ValueError, TypeError):
                        pass
        return self.decay_lambda

    # ── Reverie v2: Adaptive Lambda ────────────────────────────
    # effective_λ = base_λ × domain_multiplier × engagement_multiplier × richness_multiplier

    def _effective_lambda(self, metadata: dict, content: str = "") -> float:
        """
        Compute adaptive λ from domain, engagement, and richness factors.
        When adaptive_enabled is False, falls back to legacy _get_lambda().
        """
        base = self._get_lambda(metadata)
        if not self.adaptive_enabled:
            return base

        if not isinstance(metadata, dict):
            return base

        # 1. Domain multiplier
        dom_mult = 1.0
        doms: list[str] = metadata.get("domain") or []
        if isinstance(doms, str):
            doms = [doms]
        for d in doms:
            d_lower = str(d).strip()
            # Try exact Chinese match, then lowercase
            if d_lower in self.base_domain_multipliers:
                dom_mult = min(dom_mult, self.base_domain_multipliers[d_lower])
            elif d_lower.lower() in self.base_domain_multipliers:
                dom_mult = min(dom_mult, self.base_domain_multipliers[d_lower.lower()])
            # Also check normalized lowercase
            elif d_lower.lower() in {k.lower(): v for k, v in self.base_domain_multipliers.items()}:
                for k, v in self.base_domain_multipliers.items():
                    if k.lower() == d_lower.lower():
                        dom_mult = min(dom_mult, v)
                        break

        # 2. Engagement multiplier
        eng_mult = self._engagement_multiplier(metadata)

        # 3. Richness multiplier (content length)
        rich_mult = 1.0
        clen = len(content or metadata.get("content_snapshot") or "")
        if clen > self.richness_threshold_long:
            rich_mult = self.richness_long_multiplier
        elif clen > self.richness_threshold_short:
            rich_mult = self.richness_short_multiplier

        effective = base * dom_mult * eng_mult * rich_mult
        # Safety clamping
        effective = max(0.01, min(1.0, effective))
        return effective

    def _engagement_multiplier(self, metadata: dict) -> float:
        """
        Map domain recall rate to engagement multiplier.
        High recall rate → low multiplier (slow forget)
        Low recall rate → high multiplier (fast forget)
        """
        doms: list[str] = metadata.get("domain") or []
        if isinstance(doms, str):
            doms = [doms]
        if not doms or not self.engagement_stats:
            return 1.0

        # Find the most "engaged" domain (lowest multiplier)
        best_mult = 1.0
        min_rate, max_rate = self.engagement_range
        for d in doms:
            stats = self.engagement_stats.get(d, {})
            if not stats:
                continue
            recall_count = float(stats.get("recall_count", 0))
            domain_size = float(stats.get("domain_size", 0))
            if domain_size <= 0:
                continue
            recall_rate = recall_count / domain_size
            # Linear interpolation: high recall → near min_rate, low recall → near max_rate
            # recall_rate capped at [0, 1]; normalize: 1-recall_rate → [0, 1]
            eng = max(0.0, min(1.0, recall_rate))
            mult = max_rate - eng * (max_rate - min_rate)
            best_mult = min(best_mult, mult)

        return best_mult

    # ── Engagement stats persistence ───────────────────────

    def _stats_path(self) -> str:
        buckets_dir = getattr(self.bucket_mgr, "buckets_dir", "buckets")
        return os.path.join(buckets_dir, ENGAGEMENT_STATS_FILE)

    def _load_engagement_stats(self) -> dict[str, dict]:
        path = self._stats_path()
        try:
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    return raw
        except Exception as e:
            logger.debug(f"Failed to load engagement stats: {e}")
        return {}

    def _save_engagement_stats(self) -> None:
        if not self._engagement_dirty:
            return
        path = self._stats_path()
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.engagement_stats, f, ensure_ascii=False, indent=2)
            self._engagement_dirty = False
            logger.debug("Engagement stats saved")
        except Exception as e:
            logger.warning(f"Failed to save engagement stats: {e}")

    def record_engagement(self, bucket_id: str, metadata: dict) -> None:
        """
        Increment recall count for this bucket's domains.
        Call on each recall/touch to track re-engagement frequency.
        """
        if not self.adaptive_enabled:
            return
        doms: list[str] = metadata.get("domain") or []
        if isinstance(doms, str):
            doms = [doms]
        for d in doms:
            d = str(d).strip()
            if not d:
                continue
            if d not in self.engagement_stats:
                self.engagement_stats[d] = {"recall_count": 0, "domain_size": 0}
            self.engagement_stats[d]["recall_count"] = self.engagement_stats[d].get("recall_count", 0) + 1
            self._engagement_dirty = True

    async def recalibrate_engagement(self) -> dict[str, int]:
        """
        Periodic recalibration: scan all buckets, count per domain,
        update domain_size; persist stats.
        Returns per-domain size counts.
        """
        if not self.adaptive_enabled:
            return {}
        try:
            buckets = await self.bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            logger.warning(f"recalibrate_engagement: list_all failed: {e}")
            return {}

        # Count per domain
        domain_counts: dict[str, int] = {}
        for b in buckets:
            meta = b.get("metadata") or {}
            doms: list[str] = meta.get("domain") or []
            if isinstance(doms, str):
                doms = [doms]
            for d in doms:
                d = str(d).strip()
                if d:
                    domain_counts[d] = domain_counts.get(d, 0) + 1

        # Update stats
        for d, count in domain_counts.items():
            if d not in self.engagement_stats:
                self.engagement_stats[d] = {"recall_count": 0, "domain_size": 0}
            self.engagement_stats[d]["domain_size"] = count
            self._engagement_dirty = True

        # Remove domains no longer present
        stale = set(self.engagement_stats.keys()) - set(domain_counts.keys())
        for d in stale:
            del self.engagement_stats[d]
            self._engagement_dirty = True

        self._save_engagement_stats()
        return domain_counts

    async def load_engagement_stats_from_disk(self) -> None:
        """Load persisted engagement stats on startup."""
        self.engagement_stats = self._load_engagement_stats()
        if self.engagement_stats:
            logger.info(f"Loaded engagement stats for {len(self.engagement_stats)} domains")

    def _effective_days_since(self, metadata: dict) -> float:
        """Wall-clock days since last_active, optionally overridden by subjective tick."""
        last_active_str = metadata.get("last_active", metadata.get("created", ""))
        try:
            last_active = datetime.fromisoformat(str(last_active_str))
            days_since = max(0.0, (datetime.now() - last_active).total_seconds() / 86400)
        except (ValueError, TypeError):
            days_since = 30.0

        if self.subjective_time and getattr(self.subjective_time, "enabled", False):
            ref_tick = metadata.get("last_active_tick", metadata.get("created_tick"))
            sub_days = self.subjective_time.days_since_tick(ref_tick)
            if sub_days is not None:
                days_since = sub_days
        return days_since

    def calculate_score(self, metadata: dict) -> float:
        """
        Calculate current activity score for a memory bucket.
        计算一个记忆桶的当前活跃度得分。

        New model: short-term vs long-term weight separation.
        新模型：短期/长期权重分离。
        - Short-term (≤3 days): time_weight dominates, emotion amplifies
        - Long-term (>3 days): emotion_weight dominates, time decays to floor
        短期（≤3天）：时间权重主导，情感放大
        长期（>3天）：情感权重主导，时间衰减到底线
        """
        if not isinstance(metadata, dict):
            return 0.0

        # --- Pinned/protected buckets: never decay, importance locked to 10 ---
        if metadata.get("pinned") or metadata.get("protected"):
            return 999.0

        # --- Active decisions (unresolved): exempt from decay like pinned ---
        if metadata.get("type") == "decision" and not metadata.get("resolved", False):
            return 999.0

        # --- Permanent buckets never decay ---
        if metadata.get("type") == "permanent":
            return 999.0

        # --- Feel buckets: never decay, fixed moderate score ---
        if metadata.get("type") == "feel":
            return 50.0

        importance = max(1, min(10, int(metadata.get("importance", 5))))
        activation_count = max(1.0, float(metadata.get("activation_count", 1)))

        days_since = self._effective_days_since(metadata)

        # --- Emotion weight ---
        try:
            arousal = max(0.0, min(1.0, float(metadata.get("arousal", 0.3))))
        except (ValueError, TypeError):
            arousal = 0.3
        emotion_weight = self.emotion_base + arousal * self.arousal_boost

        # --- Time weight ---
        time_weight = self._calc_time_weight(days_since)

        # --- Short-term vs Long-term weight separation ---
        # 短期（≤3天）：time_weight 占 70%，emotion 占 30%
        # 长期（>3天）：emotion 占 70%，time_weight 占 30%
        if days_since <= 3.0:
            # Short-term: time dominates, emotion amplifies
            combined_weight = time_weight * 0.7 + emotion_weight * 0.3
        else:
            # Long-term: emotion dominates, time provides baseline
            combined_weight = emotion_weight * 0.7 + time_weight * 0.3

        # --- Base score ---
        lambda_val = self._effective_lambda(metadata)
        try:
            from subjective_time import SubjectiveTimeEngine
            lambda_val *= SubjectiveTimeEngine.mode_lambda_multiplier(metadata)
        except Exception:
            pass
        base_score = (
            importance
            * (activation_count ** 0.3)
            * math.exp(-lambda_val * days_since)
            * combined_weight
        )

        # --- Weight pool modifiers ---
        # resolved + digested (has feel) → accelerated fade: ×0.02
        # resolved only → ×0.05
        # 已处理+已消化（写过feel）→ 加速淡化：×0.02
        # 仅已处理 → ×0.05
        resolved = metadata.get("resolved", False)
        digested = metadata.get("digested", False)  # set when feel is written for this memory
        if resolved and digested:
            resolved_factor = 0.02
        elif resolved:
            resolved_factor = 0.05
        else:
            resolved_factor = 1.0
        urgency_boost = 1.5 if (arousal > 0.7 and not resolved) else 1.0

        return round(base_score * resolved_factor * urgency_boost, 4)

    # ---------------------------------------------------------
    # Execute one decay cycle
    # 执行一轮衰减周期
    # Scan all dynamic buckets → score → archive those below threshold
    # 扫描所有动态桶 → 算分 → 低于阈值的归档
    # ---------------------------------------------------------
    async def run_decay_cycle(self) -> dict:
        """
        Execute one decay cycle: iterate dynamic buckets, archive those
        scoring below threshold.
        执行一轮衰减：遍历动态桶，归档得分低于阈值的桶。

        Returns stats: {"checked": N, "archived": N, "lowest_score": X}
        """
        try:
            buckets = await self.bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            logger.error(f"Failed to list buckets for decay / 衰减周期列桶失败: {e}")
            return {"checked": 0, "archived": 0, "lowest_score": 0, "error": str(e)}

        checked = 0
        archived = 0
        auto_resolved = 0
        lowest_score = float("inf")

        for bucket in buckets:
            meta = bucket.get("metadata", {})

            # Skip permanent / pinned / protected / feel / immutable buckets
            # 跳过固化桶、钉选/保护桶、feel 桶、不可变桶
            if meta.get("type") in ("permanent", "feel") or meta.get("pinned") or meta.get("protected"):
                continue
            if meta.get("immutable"):
                continue
            # Active decisions stay in dynamic/ until explicitly resolved
            if meta.get("type") == "decision" and not meta.get("resolved", False):
                continue

            checked += 1

            # --- Auto-resolve: imp≤4 + >30 days old + not resolved → auto resolve ---
            # --- 自动结案：重要度≤4 + 超过30天 + 未解决 → 自动 resolve ---
            # Decision buckets never auto-resolve; only trace(resolved=1) retires them.
            if not meta.get("resolved", False) and meta.get("type") != "decision":
                imp = int(meta.get("importance", 5))
                last_active_str = meta.get("last_active", meta.get("created", ""))
                try:
                    last_active = datetime.fromisoformat(str(last_active_str))
                    days_since = (datetime.now() - last_active).total_seconds() / 86400
                except (ValueError, TypeError):
                    days_since = 999
                if imp <= 4 and days_since > 30:
                    try:
                        await self.bucket_mgr.update(bucket["id"], resolved=True)
                        meta["resolved"] = True  # refresh local meta so resolved_factor applies this cycle
                        auto_resolved += 1
                        logger.info(
                            f"Auto-resolved / 自动结案: "
                            f"{meta.get('name', bucket['id'])} "
                            f"(imp={imp}, days={days_since:.0f})"
                        )
                    except Exception as e:
                        logger.warning(f"Auto-resolve failed / 自动结案失败: {e}")

            try:
                score = self.calculate_score(meta)
            except Exception as e:
                logger.warning(
                    f"Score calculation failed for {bucket.get('id', '?')} / "
                    f"计算得分失败: {e}"
                )
                continue

            lowest_score = min(lowest_score, score)

            # --- Below threshold → archive (simulate forgetting) ---
            # --- 低于阈值 → 归档（模拟遗忘）---
            if score < self.threshold:
                try:
                    success = await self.bucket_mgr.archive(bucket["id"])
                    if success:
                        archived += 1
                        logger.info(
                            f"Decay archived / 衰减归档: "
                            f"{meta.get('name', bucket['id'])} "
                            f"(score={score:.4f}, threshold={self.threshold})"
                        )
                except Exception as e:
                    logger.warning(
                        f"Archive failed for {bucket.get('id', '?')} / "
                        f"归档失败: {e}"
                    )

        result = {
            "checked": checked,
            "archived": archived,
            "auto_resolved": auto_resolved,
            "lowest_score": lowest_score if checked > 0 else 0,
        }
        logger.info(f"Decay cycle complete / 衰减周期完成: {result}")
        try:
            from audit_hooks import after_batch_mutation
            await after_batch_mutation(
                f"decay cycle: checked={checked} archived={archived}",
            )
        except Exception:
            pass
        try:
            from integrity import verify_all
            report = verify_all()
            if not report.ok:
                logger.warning(
                    "Integrity verify after decay: broken_chain=%s modified=%d missing=%d",
                    report.broken_chain,
                    len(report.modified),
                    len(report.missing),
                )
            else:
                logger.info("Integrity verify after decay: ok")
        except Exception as e:
            logger.warning("Integrity verify after decay failed: %s", e)
        return result

    # ---------------------------------------------------------
    # Background decay task management
    # 后台衰减任务管理
    # ---------------------------------------------------------
    async def ensure_started(self) -> None:
        """
        Ensure the decay engine is started (lazy init on first call).
        确保衰减引擎已启动（懒加载，首次调用时启动）。
        """
        if not self._running:
            await self.start()

    async def start(self) -> None:
        """Start the background decay loop.
        启动后台衰减循环。"""
        if self._running:
            return
        self._running = True
        # Load engagement stats from disk
        await self.load_engagement_stats_from_disk()
        self._task = asyncio.create_task(self._background_loop())
        logger.info(
            f"Decay engine started (adaptive={'on' if self.adaptive_enabled else 'off'}), "
            f"interval: {self.check_interval}h / "
            f"衰减引擎已启动，检查间隔: {self.check_interval} 小时"
        )

    async def stop(self) -> None:
        """Stop the background decay loop.
        停止后台衰减循环。"""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Decay engine stopped / 衰减引擎已停止")

    async def _background_loop(self) -> None:
        """Background loop: run decay → sleep → repeat.
        后台循环体：执行衰减 → 睡眠 → 重复。"""
        first = True
        while self._running:
            if first and self.skip_startup:
                logger.info("Decay startup cycle skipped (skip_startup_cycle=true), "
                            "next in %sh", self.check_interval)
                first = False
                self.skip_startup = False
            else:
                try:
                    # Recalibrate engagement stats each cycle
                    if self.adaptive_enabled:
                        try:
                            await self.recalibrate_engagement()
                        except Exception as e:
                            logger.warning(f"Engagement recalibration failed: {e}")
                    await self.run_decay_cycle()
                    if self.dedup_engine:
                        try:
                            dedup_result = await self.dedup_engine.run_full_cycle()
                            logger.info(f"Dedup after decay cycle: {dedup_result}")
                        except Exception as e:
                            logger.warning(f"Dedup cycle after decay failed: {e}")
                except Exception as e:
                    logger.error(f"Decay cycle error / 衰减周期出错: {e}")
                first = False
            # --- Wait for next cycle / 等待下一个周期 ---
            try:
                await asyncio.sleep(self.check_interval * 3600)
            except asyncio.CancelledError:
                break
