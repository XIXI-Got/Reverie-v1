# ============================================================
# Module: Subjective Time Engine (subjective_time.py)
# Phase 8: session mode + tick-based subjective clock
#
# tick 主观时间计数器：以对话 tick 而非墙钟衡量记忆"多久以前"。
# mode 字段：companion（默认）/ playful / transient，影响衰减速率。
# 状态持久化至 buckets_dir/.subjective_state.json
# ============================================================

import os
import json
import logging

logger = logging.getLogger("reverie.subjective")

VALID_MODES = ("companion", "playful", "transient")
MODE_LAMBDA_MULT = {
    "companion": 1.0,
    "playful": 1.25,
    "transient": 2.0,
}


class SubjectiveTimeEngine:
    """In-session subjective clock + interaction mode registry."""

    def __init__(self, config: dict):
        self.cfg = config.get("subjective_time", {}) or {}
        self.enabled = bool(self.cfg.get("enabled", True))
        self.ticks_per_day = max(1, int(self.cfg.get("ticks_per_subjective_day", 48)))
        default_mode = str(self.cfg.get("default_mode", "companion"))
        self.default_mode = default_mode if default_mode in VALID_MODES else "companion"
        buckets_dir = config.get("buckets_dir", "buckets")
        self._state_path = os.path.join(buckets_dir, ".subjective_state.json")
        self._tick = 0
        self._mode = self.default_mode
        self._load()

    def _load(self) -> None:
        try:
            if os.path.exists(self._state_path):
                with open(self._state_path, "r", encoding="utf-8") as f:
                    data = json.load(f) or {}
                self._tick = max(0, int(data.get("tick", 0)))
                mode = data.get("mode", self.default_mode)
                self._mode = mode if mode in VALID_MODES else self.default_mode
        except Exception as e:
            logger.warning(f"subjective state load failed: {e}")

    def _save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self._state_path) or ".", exist_ok=True)
            with open(self._state_path, "w", encoding="utf-8") as f:
                json.dump({"tick": self._tick, "mode": self._mode}, f, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"subjective state save failed: {e}")

    @property
    def tick(self) -> int:
        return self._tick

    @property
    def mode(self) -> str:
        return self._mode

    def subjective_days(self) -> float:
        return self._tick / float(self.ticks_per_day)

    def advance(self, n: int = 1) -> dict:
        if self.enabled:
            self._tick = max(0, self._tick + max(0, int(n)))
            self._save()
        return self.get_state()

    def set_mode(self, mode: str) -> dict:
        if mode not in VALID_MODES:
            raise ValueError(f"mode must be one of {VALID_MODES}")
        self._mode = mode
        self._save()
        return self.get_state()

    def get_state(self) -> dict:
        return {
            "enabled": self.enabled,
            "tick": self._tick,
            "mode": self._mode,
            "subjective_days": round(self.subjective_days(), 4),
            "ticks_per_subjective_day": self.ticks_per_day,
        }

    def current_tick_for_memory(self) -> int | None:
        if not self.enabled:
            return None
        return self._tick

    def days_since_tick(self, ref_tick: int | None) -> float | None:
        """Subjective days elapsed since ref_tick (typically last_active_tick)."""
        if not self.enabled or ref_tick is None:
            return None
        try:
            delta = max(0, self._tick - int(ref_tick))
            return delta / float(self.ticks_per_day)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def normalize_mode(mode: str | None, fallback: str = "companion") -> str:
        if mode and str(mode) in VALID_MODES:
            return str(mode)
        return fallback if fallback in VALID_MODES else "companion"

    @staticmethod
    def mode_lambda_multiplier(metadata: dict) -> float:
        mode = SubjectiveTimeEngine.normalize_mode((metadata or {}).get("mode"))
        return MODE_LAMBDA_MULT.get(mode, 1.0)
