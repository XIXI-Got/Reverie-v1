# ============================================================
# Module: Performance Metrics Collector (metrics.py)
# Simple structured logging and metrics for Vestige.
# ============================================================

import time
import logging
import contextlib
from collections import defaultdict

logger = logging.getLogger("ripple.metrics")


class MetricsCollector:
    def __init__(self):
        self._counters: dict[str, int] = defaultdict(int)
        self._timers: dict[str, list[float]] = defaultdict(list)
        self._gauges: dict[str, float] = {}

    def increment(self, name: str, value: int = 1) -> None:
        self._counters[name] += value

    def timing(self, name: str, duration_ms: float) -> None:
        self._timers[name].append(duration_ms)
        # Keep only last 100 samples to bound memory
        if len(self._timers[name]) > 100:
            self._timers[name] = self._timers[name][-100:]

    def gauge(self, name: str, value: float) -> None:
        self._gauges[name] = value

    def get_counters(self) -> dict[str, int]:
        return dict(self._counters)

    def get_timers(self) -> dict[str, dict]:
        result: dict[str, dict] = {}
        for name, samples in self._timers.items():
            if samples:
                result[name] = {
                    "count": len(samples),
                    "avg_ms": round(sum(samples) / len(samples), 2),
                    "max_ms": round(max(samples), 2),
                    "min_ms": round(min(samples), 2),
                }
        return result

    def get_gauges(self) -> dict[str, float]:
        return dict(self._gauges)

    def snapshot(self) -> dict:
        return {
            "counters": self.get_counters(),
            "timers": self.get_timers(),
            "gauges": self.get_gauges(),
        }


# Global singleton
metrics = MetricsCollector()


@contextlib.contextmanager
def measure(name: str):
    """Context manager to time a code block and record the duration."""
    start = time.perf_counter()
    try:
        yield
    finally:
        elapsed = (time.perf_counter() - start) * 1000  # ms
        metrics.timing(name, elapsed)
        if elapsed > 1000:
            logger.warning(f"SLOW [{name}]: {elapsed:.0f}ms")
