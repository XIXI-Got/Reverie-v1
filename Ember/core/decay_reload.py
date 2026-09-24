# Hot-reload card decay curve params without restarting the background loop.
from __future__ import annotations

import copy
import json
import logging
import os
from typing import Any

from utils import now_iso

logger = logging.getLogger("ember.decay")

CHANGE_LOG_NAME = "change_log.jsonl"


def deep_merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base) if isinstance(base, dict) else {}
    if not isinstance(patch, dict):
        return out
    for key, val in patch.items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], val)
        else:
            out[key] = copy.deepcopy(val)
    return out


def snapshot_decay_params(engine: Any) -> dict:
    """Small param snapshot for logs / tests (live DecayManager fields)."""
    if engine is None:
        return {}
    snap: dict[str, Any] = {}
    if hasattr(engine, "personal_params"):
        p = dict(getattr(engine, "personal_params") or {})
        snap["personal_lambda"] = p.get("lambda")
        snap["technical_half_life"] = getattr(engine, "technical_half_life", None)
        snap["opinion_half_life"] = getattr(engine, "opinion_half_life", None)
        snap["check_interval_hours"] = getattr(engine, "check_interval_hours", None)
        snap["archive_threshold"] = getattr(engine, "archive_threshold", None)
        snap["domain_multipliers"] = dict(getattr(engine, "domain_multipliers", None) or {})
    return snap


def append_change_log(buckets_dir: str, entry: dict) -> str:
    root = os.path.join(buckets_dir or "buckets", "derived")
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, CHANGE_LOG_NAME)
    rec = {"ts": now_iso(), **entry}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return path


def apply_decay_hot_reload(
    config: dict,
    decay_updates: dict,
    *,
    card_decay: Any = None,
    buckets_dir: str | None = None,
) -> dict:
    """Merge decay YAML, reload the live DecayManager in place, append change_log.

    The background 24h loop stays on the same instance (its ``self``), so chat
    is not interrupted. Curve fields are replaced before the next run_cycle.
    """
    if not isinstance(decay_updates, dict) or not decay_updates:
        return {"updated": []}
    old_cfg = copy.deepcopy(config.get("decay") or {})
    card_from = snapshot_decay_params(card_decay)
    merged = deep_merge(old_cfg, decay_updates)
    config["decay"] = merged
    if card_decay is not None and hasattr(card_decay, "reload_params"):
        card_decay.reload_params(config)
    to_card = snapshot_decay_params(card_decay)
    log_from = {"config": old_cfg, "card_engine": card_from}
    log_to = {"config": merged, "card_engine": to_card}
    try:
        append_change_log(
            buckets_dir or config.get("buckets_dir", "buckets"),
            {"change": "decay_params", "from": log_from, "to": log_to},
        )
    except Exception as e:
        logger.warning("decay change_log write failed: %s", e)
    logger.info("decay params hot-reloaded lambda %s -> %s", old_cfg.get("lambda"), merged.get("lambda"))
    return {
        "updated": ["decay"],
        "from": log_from,
        "to": log_to,
    }
