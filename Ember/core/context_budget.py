# ============================================================
# Context token budget (#42) �� memory injection cap + downgrade
# ============================================================

from __future__ import annotations

import hashlib
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any

from utils import atomic_json_write, derived_dir, load_config, now_iso

logger = logging.getLogger("ember.context_budget")

_KIND_RANK = {
    "gist": 0,
    "narrative": 1,
    "persona": 2,
    "surface": 3,
    "distant": 4,
}


def budget_cfg(config: dict | None = None) -> dict[str, Any]:
    cfg = config or load_config()
    raw = cfg.get("context_budget")
    return raw if isinstance(raw, dict) else {}


def estimate_tokens(text: str) -> int:
    """Rough token estimate (mixed CJK/Latin)."""
    s = str(text or "")
    if not s:
        return 0
    cjk = sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")
    other = len(s) - cjk
    return max(1, int(cjk * 0.7 + other / 4))


def resolve_model_profile(config: dict, model: str | None) -> dict[str, Any]:
    bcfg = budget_cfg(config)
    profiles = bcfg.get("model_profiles") if isinstance(bcfg.get("model_profiles"), dict) else {}
    name = str(model or "").strip()
    if name and name in profiles:
        return dict(profiles[name])
    return dict(profiles.get("default") or {"context_limit": 32768, "budget_ratio": 0.6})


DEEPSEEK_CONTEXT_WINDOW = 1_000_000
_INJECTION_MARKERS = (
    "【浮现记忆】",
    "【相关记忆】",
    "【当前会话】",
    "【记忆续写】",
    "【种子上下文】",
    "【版本日志】",
    "【会话上下文】",
)


def resolve_context_window(config: dict | None, model: str | None) -> int:
    """Full model context window for the occupancy meter (not memory-injection budget)."""
    name = str(model or "").strip().lower()
    if "deepseek" in name:
        return DEEPSEEK_CONTEXT_WINDOW
    prof = resolve_model_profile(config or {}, model)
    window = int(prof.get("context_window") or 0)
    if window > 0:
        return window
    return max(1024, int(prof.get("context_limit") or 32768))


def _message_text_for_tokens(m: dict) -> str:
    parts: list[str] = []
    content = m.get("content")
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for p in content:
            if isinstance(p, dict):
                parts.append(str(p.get("text") or p.get("content") or ""))
            elif p:
                parts.append(str(p))
    calls = m.get("tool_calls")
    if calls:
        try:
            parts.append(json.dumps(calls, ensure_ascii=False))
        except (TypeError, ValueError):
            parts.append(str(calls))
    return "\n".join(parts)


def is_compressed_context_message(m: dict) -> bool:
    """Memory injection / gist blocks — excluded from the live-context meter."""
    text = _message_text_for_tokens(m).lstrip()
    return any(text.startswith(mark) for mark in _INJECTION_MARKERS)


def estimate_live_context_tokens(messages: list | None) -> int:
    """Token estimate of the prompt excluding compressed memory injection."""
    from utils import count_tokens_approx

    total = 0
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        if is_compressed_context_message(m):
            continue
        total += count_tokens_approx(_message_text_for_tokens(m))
    return total


def context_usage_payload(messages: list | None, config: dict | None, model: str | None) -> dict[str, Any]:
    used = estimate_live_context_tokens(messages)
    limit = resolve_context_window(config, model)
    pct = round(min(100.0, (used / limit) * 100.0), 2) if limit else 0.0
    return {"used": used, "limit": limit, "pct": pct}


def resolve_total_budget_tokens(config: dict, model: str | None) -> int:
    bcfg = budget_cfg(config)
    manual = int(bcfg.get("total_budget") or 0)
    if manual > 0:
        return manual
    prof = resolve_model_profile(config, model)
    limit = int(prof.get("context_limit") or 32768)
    ratio = float(prof.get("budget_ratio") or 0.6)
    return max(256, int(limit * ratio))


def snap_memory_share(share: float | None) -> float:
    """UI / storage: memory share snaps to 10% steps in [0.10, 0.80]."""
    try:
        raw = float(share if share is not None else 0.3)
    except (TypeError, ValueError):
        raw = 0.3
    stepped = round(raw * 10) / 10.0
    return max(0.10, min(0.80, stepped))


def memory_budget_tokens(config: dict, model: str | None) -> int:
    bcfg = budget_cfg(config)
    total = resolve_total_budget_tokens(config, model)
    share = snap_memory_share(bcfg.get("memory_share"))
    return max(64, int(total * share))


def memory_budget_soft_cap(config: dict, model: str | None) -> int:
    """Soft cut: allow up to +5% over the nominal memory budget before hard downgrade."""
    return max(64, int(memory_budget_tokens(config, model) * 1.05))


@dataclass
class MemoryLineItem:
    line: str
    kind: str = "surface"
    priority: int = 3

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.line)


def _truncate_line(text: str, max_tokens: int) -> str:
    if max_tokens <= 0:
        return text
    if estimate_tokens(text) <= max_tokens:
        return text
    # Binary search char cut by token estimate
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if estimate_tokens(text[:mid]) <= max_tokens:
            lo = mid
        else:
            hi = mid - 1
    cut = text[:lo].rstrip()
    if cut and not cut.endswith("\u2026"):
        cut += "\u2026"
    return cut or text[: max(1, lo)]


def apply_memory_line_budget(
    lines: list[str],
    kinds: list[str] | None,
    *,
    config: dict,
    model: str | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """
    Enforce memory injection budget with downgrade steps (#42):
    1) drop distant  2) cap surface count  3) truncate previews  4) gist-only
    """
    bcfg = budget_cfg(config)
    nominal = memory_budget_tokens(config, model)
    soft_cap = memory_budget_soft_cap(config, model)
    per_item = max(32, int(bcfg.get("per_item_max_tokens") or 400))
    surface_max = max(1, int(bcfg.get("surface_max_items") or 6))

    kind_list = list(kinds or [])
    while len(kind_list) < len(lines):
        kind_list.append("surface")
    kind_list = kind_list[: len(lines)]

    items = [
        MemoryLineItem(line=ln, kind=kind_list[i], priority=_KIND_RANK.get(kind_list[i], 3))
        for i, ln in enumerate(lines)
        if str(ln or "").strip()
    ]

    log: dict[str, Any] = {
        "cap_tokens": soft_cap,
        "nominal_cap_tokens": nominal,
        "soft_tolerance_pct": 5,
        "initial_tokens": sum(it.tokens for it in items),
        "steps": [],
    }

    def total_tokens() -> int:
        return sum(it.tokens for it in items)

    # Soft cut: only downgrade when over nominal +5%
    cap = soft_cap

    # Step 1 — drop distant (lowest narrative priority first within distant)
    while total_tokens() > cap and any(it.kind == "distant" for it in items):
        drop_idx = max(
            (i for i, it in enumerate(items) if it.kind == "distant"),
            key=lambda i: items[i].priority,
        )
        removed = items.pop(drop_idx)
        log["steps"].append({"action": "drop_distant", "tokens": removed.tokens})

    # Step 2 �� cap surface + distant count (keep gist/narrative/persona)
    surf_indices = [i for i, it in enumerate(items) if it.kind in ("surface", "distant")]
    while len(surf_indices) > surface_max:
        drop_idx = surf_indices.pop()
        removed = items.pop(drop_idx)
        log["steps"].append({"action": "drop_surface_cap", "tokens": removed.tokens})
        surf_indices = [i for i, it in enumerate(items) if it.kind in ("surface", "distant")]

    # Step 3 �� truncate previews
    if total_tokens() > cap:
        for it in items:
            if it.kind in ("gist", "persona"):
                continue
            new_line = _truncate_line(it.line, per_item)
            if new_line != it.line:
                log["steps"].append({
                    "action": "truncate",
                    "kind": it.kind,
                    "before": it.tokens,
                    "after": estimate_tokens(new_line),
                })
                it.line = new_line

    # Step 4 �� gist-only fallback
    if total_tokens() > cap:
        kept = [it for it in items if it.kind == "gist"]
        if kept:
            dropped = len(items) - len(kept)
            items = kept
            log["steps"].append({"action": "gist_only", "dropped": dropped})

    out_lines = [it.line for it in items]
    log["final_tokens"] = sum(it.tokens for it in items)
    log["cap_tokens"] = soft_cap
    log["nominal_cap_tokens"] = nominal
    log["memory_share"] = snap_memory_share(bcfg.get("memory_share"))
    log["final_share_pct"] = (
        round(log["final_tokens"] / nominal * 100, 1) if nominal > 0 else 0.0
    )
    log["within_cap"] = log["final_tokens"] <= soft_cap
    log["within_nominal"] = log["final_tokens"] <= nominal
    if not log["within_cap"]:
        logger.warning(
            "memory budget still over soft cap after downgrade: %d > %d (nominal %d)",
            log["final_tokens"],
            soft_cap,
            nominal,
        )
    return out_lines, log


# ���� mark / compact append-only store (REST + MCP) ����������������������������������

def _marks_path(config: dict) -> str:
    return os.path.join(derived_dir(config), "context_marks.jsonl")


def _compacts_path(config: dict) -> str:
    return os.path.join(derived_dir(config), "context_compacts.jsonl")


def _refs_fingerprint(refs: list[Any]) -> str:
    payload = json.dumps(refs, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def record_context_mark(
    config: dict,
    *,
    session_id: str,
    used_tokens: int,
    marks: list[Any] | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    cap = memory_budget_tokens(config, model)
    total = resolve_total_budget_tokens(config, model)
    used = max(0, int(used_tokens or 0))
    remaining = max(0, total - used)
    mem_remaining = max(0, cap - used)

    entry = {
        "ts": now_iso(),
        "session_id": str(session_id or ""),
        "used_tokens": used,
        "marks": marks or [],
        "total_budget": total,
        "memory_budget": cap,
        "remaining": remaining,
        "memory_remaining": mem_remaining,
    }
    path = _marks_path(config)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    suggestion = "ok"
    if mem_remaining < cap * 0.15:
        suggestion = "compact_or_tighten"
    elif mem_remaining < cap * 0.35:
        suggestion = "reduce_surface"

    return {**entry, "suggestion": suggestion}


def record_context_compact(
    config: dict,
    *,
    session_id: str,
    overflow_refs: list[Any],
    action: str = "gist",
    model: str | None = None,
) -> dict[str, Any]:
    action = str(action or "gist").strip().lower()
    if action not in ("gist", "decay"):
        raise ValueError("action must be gist or decay")

    fp = _refs_fingerprint(overflow_refs)
    path = _compacts_path(config)
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if (
                    row.get("session_id") == session_id
                    and row.get("refs_fingerprint") == fp
                    and row.get("action") == action
                ):
                    return {
                        "status": "duplicate",
                        "idempotent": True,
                        "entry": row,
                        "memory_budget": memory_budget_tokens(config, model),
                    }

    entry = {
        "ts": now_iso(),
        "session_id": str(session_id or ""),
        "action": action,
        "refs_fingerprint": fp,
        "overflow_refs": overflow_refs,
        "status": "recorded",
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # Full gist/decay execution lands in #41; skeleton records intent only.
    return {
        "status": "recorded",
        "idempotent": False,
        "entry": entry,
        "memory_budget": memory_budget_tokens(config, model),
        "note": "compact recorded; gist/decay execution wired in #41",
    }


def list_budget_presets(config: dict | None = None) -> dict[str, Any]:
    cfg = config or load_config()
    presets = budget_cfg(cfg).get("presets")
    return presets if isinstance(presets, dict) else {}


def apply_budget_preset(config: dict, preset_name: str) -> dict[str, Any]:
    """Apply named preset snapshot to live config (in-memory + audit log)."""
    presets = list_budget_presets(config)
    if preset_name not in presets:
        raise KeyError(f"unknown preset: {preset_name}")
    snap = presets[preset_name]
    if not isinstance(snap, dict):
        raise ValueError(f"preset {preset_name} must be an object")

    bcfg = budget_cfg(config)
    for key, val in snap.items():
        if key == "decay":
            decay = config.setdefault("decay", {})
            if isinstance(val, dict):
                decay.update(val)
        elif key == "surfacing":
            surf = config.setdefault("surfacing", {})
            if isinstance(val, dict):
                surf.update(val)
        else:
            bcfg[key] = val
    config["context_budget"] = bcfg

    audit_path = os.path.join(derived_dir(config), "context_preset_audit.jsonl")
    os.makedirs(os.path.dirname(audit_path), exist_ok=True)
    with open(audit_path, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "ts": now_iso(),
            "preset": preset_name,
            "keys": sorted(snap.keys()),
        }, ensure_ascii=False) + "\n")

    return {"preset": preset_name, "applied_keys": sorted(snap.keys())}


def _budget_usage_log_path(config: dict) -> str:
    return os.path.join(derived_dir(config), "context_budget_usage.jsonl")


def append_budget_usage_log(config: dict, entry: dict[str, Any]) -> None:
    """Append one injection budget observation (for config debug stats)."""
    path = _budget_usage_log_path(config)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    row = {"ts": now_iso(), **entry}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_recent_budget_usage(config: dict | None = None, *, limit: int = 50) -> list[dict[str, Any]]:
    cfg = config or load_config()
    path = _budget_usage_log_path(cfg)
    if not os.path.isfile(path):
        return []
    rows: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows[-limit:]


def read_last_applied_preset(config: dict | None = None) -> str | None:
    """Return the most recently applied budget preset name, if any."""
    cfg = config or load_config()
    path = os.path.join(derived_dir(cfg), "context_preset_audit.jsonl")
    if not os.path.isfile(path):
        return None
    last: str | None = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            preset = row.get("preset")
            if isinstance(preset, str) and preset.strip():
                last = preset.strip()
    return last


def preview_budget_preset(config: dict, preset_name: str) -> dict[str, Any]:
    """Return human-readable diff if preset were applied (does not mutate config)."""
    presets = list_budget_presets(config)
    if preset_name not in presets:
        raise KeyError(f"unknown preset: {preset_name}")
    snap = presets[preset_name]
    if not isinstance(snap, dict):
        raise ValueError(f"preset {preset_name} must be an object")

    bcfg = budget_cfg(config)
    decay = config.get("decay") or {}
    changes: list[dict[str, Any]] = []

    for key, val in snap.items():
        if key == "decay" and isinstance(val, dict):
            dm = (decay.get("domain_multipliers") or {}) if isinstance(decay, dict) else {}
            for dk, dv in val.get("domain_multipliers", {}).items():
                old = dm.get(dk)
                if old != dv:
                    changes.append({
                        "key": f"decay.domain_multipliers.{dk}",
                        "from": old,
                        "to": dv,
                    })
        elif key == "surfacing":
            continue
        else:
            old = bcfg.get(key)
            if old != val:
                changes.append({"key": key, "from": old, "to": val})

    return {"preset": preset_name, "changes": changes}
