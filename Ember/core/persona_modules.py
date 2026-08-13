# -*- coding: utf-8 -*-
# ============================================================
# Module: Persona calibration modules (persona_modules.py) - v4 #41+
# Six-module schema, block migration, trial render, scoring helpers.
# Calibration only; does not affect chat injection.
# ============================================================

from __future__ import annotations

import json
import re
from typing import Any

from persona_blocks import (
    blocks_to_tone_anchor,
    format_rhythm_from_stats,
    format_surface_from_stats,
    merge_blocks_with_stats,
    normalize_blocks,
    stats_summary_for_analysis,
)

MODULE_KEYS = ("core", "voice", "posture", "boundary", "catchphrase", "surface")

LLM_DIMENSIONS = (
    "language_fidelity",
    "posture_stability",
    "boundary_integrity",
    "persona_coherence",
    "scene_resilience",
    "catchphrase_accuracy",
)

# Low LLM dimension -> modules to revise (ANCHOR is internal-only, not in MODULE_KEYS)
DIMENSION_TO_MODULES: dict[str, tuple[str, ...]] = {
    "language_fidelity": ("voice", "surface"),
    "posture_stability": ("posture",),
    "boundary_integrity": ("boundary",),
    "persona_coherence": ("core", "posture"),
    "scene_resilience": ("core", "_anchor"),
    "catchphrase_accuracy": ("catchphrase",),
}

MODULE_LLM_REVISABLE = ("core", "voice", "posture", "boundary", "catchphrase")
MODULE_RULE_REVISABLE = ("surface",)

TRIAL_SYSTEM_MODULES_TMPL = (
    "\u4f60\u662f\u4e00\u4e2a\u5bf9\u8bdd\u52a9\u624b\u3002"
    "\u8bf7\u4e25\u683c\u6309\u4e0b\u5217 persona \u6a21\u5757\u56de\u590d\u7528\u6237\uff1b"
    "\u4e0d\u8981\u5f15\u7528\u8bb0\u5fc6\u6216\u65e7\u5267\u60c5\u3002\n\n"
    "\u3010CORE \u6838\u5fc3\u8eab\u4efd\u4e0e\u4fe1\u5ff5\u3011\n{core}\n\n"
    "\u3010VOICE \u8bed\u8a00\u6307\u7eb9\u3011\n{voice}\n\n"
    "\u3010POSTURE \u4e92\u52a8\u59ff\u6001\u3011\n{posture}\n\n"
    "\u3010BOUNDARY \u884c\u4e3a\u7981\u533a\u3011\n{boundary}\n\n"
    "\u3010CATCHPHRASE \u53e3\u5934\u7985\u4e0e\u6807\u5fd7\u53cd\u5e94\u3011\n{catchphrase_lines}\n\n"
    "\u3010SURFACE \u8868\u5c42\u683c\u5f0f\u3011\n{surface}{exemplars_block}\n"
    "\u53ea\u8f93\u51fa\u56de\u590d\u6b63\u6587\uff0c\u4e0d\u8981\u89e3\u91ca\u89c4\u5219\u3002"
)

STYLE_ANALYSIS_PROMPT_V3 = (
    "\u4f60\u662f\u4e00\u4e2a\u5bf9\u8bdd\u98ce\u683c\u5206\u6790\u5668\u3002"
    "\u6839\u636e\u52a9\u624b\u4fa7\u6837\u672c\u8f93\u51fa persona \u6a21\u5757 JSON\u3002\n\n"
    "\u8f93\u51fa\u7eaf JSON\uff1a\n"
    "{\n"
    '  "modules": {\n'
    '    "core": "20~60\u5b57\uff1a\u6838\u5fc3\u8eab\u4efd\u4e0e\u4fe1\u5ff5",\n'
    '    "voice": "50~120\u5b57\uff1a\u8bed\u8a00\u6307\u7eb9\u3001\u7981\u7528\u8bcd\u3001\u6807\u5fd7\u53e5\u5f0f",\n'
    '    "posture": "1~3\u53e5\uff1a\u5bf9\u8bdd\u59ff\u6001\u4e0e\u5178\u578b\u56de\u5e94\u6a21\u5f0f\uff08\u542b\u793a\u4f8b\uff09",\n'
    '    "boundary": "\u81f3\u5c112\u6761\uff1a\u7edd\u4e0d\u505a/\u7edd\u4e0d\u8bf4/\u7edd\u4e0d\u6d41\u9732",\n'
    '    "catchphrase": [{"trigger": "\u8bcd", "response_pattern": "\u56de\u5e94\u6a21\u5f0f"}],\n'
    '    "surface": "\u53e5\u957f\u3001\u6bb5\u843d\u3001emoji \u89c4\u5219"\n'
    "  },\n"
    '  "posture_hints": "\u53ef\u9009\u8865\u5145",\n'
    '  "boundary_hints": "\u53ef\u9009\u8865\u5145"\n'
    "}\n\n"
    "\u8bf7\u6839\u636e\u5bf9\u8bdd\u63a8\u65ad\u89d2\u8272\u59ff\u6001\uff08\u5982\u662f\u5426\u7528\u95ee\u9898\u56de\u7b54\u95ee\u9898\u3001"
    "\u662f\u5426\u907f\u514d\u76f4\u63a5\u8868\u8fbe\u5173\u5fc3\u3001\u662f\u5426\u4e60\u60ef\u8bc4\u5224\u5bf9\u65b9\uff09\uff0c"
    "\u7ed9\u51fa\u5177\u4f53\u53cd\u5e94\u6a21\u5f0f\u63cf\u8ff0\u3002\n"
    "\u8bf7\u63a8\u65ad\u8be5\u89d2\u8272\u7edd\u5bf9\u4e0d\u4f1a\u505a\u7684\u4e8b\u6216\u8bf4\u7684\u8bdd\uff08\u81f3\u5c112\u6761\uff09\u3002"
)

JUDGE_PROMPT_MODULES_V2 = (
    "\u4f60\u662f\u4eba\u683c\u4e00\u81f4\u6027\u8bc4\u5ba1\u5458\u3002"
    "\u5bf9\u6bd4\u300c\u53c2\u8003\u300d\u4e0e\u300c\u8bd5\u5199\u300d\uff0c\u53ea\u8bc4\u4ef7\u98ce\u683c\u4e0e\u884c\u4e3a\u6a21\u5f0f\uff0c\u4e0d\u6bd4\u5185\u5bb9\u76f8\u5173\u6027\u3002\n\n"
    "\u8bf7\u5bf9\u4ee5\u4e0b 6 \u7ef4\u5ea6\u6253 0~100 \u5206\uff0c\u5e76\u6307\u51fa\u9700\u4fee\u8ba2\u7684\u6a21\u5757\u4e0e\u5efa\u8bae\uff1a\n"
    "- language_fidelity \u8bed\u8a00\u5916\u58f3\n"
    "- posture_stability \u4e92\u52a8\u59ff\u6001\u7a33\u5b9a\n"
    "- boundary_integrity \u89d2\u8272\u8fb9\u754c\n"
    "- persona_coherence \u6df1\u5c42\u4eba\u683c\u81ea\u6d3d\n"
    "- scene_resilience \u573a\u666f\u8fc1\u79fb\u7a33\u5b9a\n"
    "- catchphrase_accuracy \u53e3\u5934\u7985\u4e0e\u6807\u5fd7\u53cd\u5e94\n\n"
    "\u8f93\u51fa\u7eaf JSON\uff1a\n"
    "{\n"
    '  "scores": {\n'
    '    "language_fidelity": 0,\n'
    '    "posture_stability": 0,\n'
    '    "boundary_integrity": 0,\n'
    '    "persona_coherence": 0,\n'
    '    "scene_resilience": 0,\n'
    '    "catchphrase_accuracy": 0\n'
    "  },\n"
    '  "weak_modules": ["POSTURE"],\n'
    '  "suggestions": {"POSTURE": "\u5177\u4f53\u5efa\u8bae"}\n'
    "}"
)

REVISE_MODULE_PROMPTS: dict[str, str] = {
    "core": (
        "\u4f60\u662f CORE \u6a21\u5757\u4fee\u8ba2\u5668\u3002"
        "\u6839\u636e\u8bc4\u4f30\u5efa\u8bae\u4fee\u8ba2\u6838\u5fc3\u8eab\u4efd\u4e0e\u4fe1\u5ff5\uff0820~60\u5b57\uff09\u3002\n"
        '\u8f93\u51fa\u7eaf JSON\uff1a{"core": "..."}'
    ),
    "voice": (
        "\u4f60\u662f VOICE \u6a21\u5757\u4fee\u8ba2\u5668\u3002"
        "\u5305\u542b\u9ad8\u9891\u8bcd\u3001\u7981\u7528\u8bcd(\u22648\u4e2a)\u3001\u6807\u5fd7\u53e5\u5f0f\u793a\u4f8b\u3002\n"
        '\u8f93\u51fa\u7eaf JSON\uff1a{"voice": "..."}'
    ),
    "posture": (
        "\u4f60\u662f POSTURE \u6a21\u5757\u4fee\u8ba2\u5668\u3002"
        "\u6839\u636e\u5bf9\u8bdd\u7247\u6bb5\u4e0e\u5efa\u8bae\uff0c"
        "\u7528\u5177\u4f53\u56de\u5e94\u6a21\u5f0f\u793a\u4f8b\u4fee\u8ba2\u4e92\u52a8\u59ff\u6001\u3002\n"
        '\u8f93\u51fa\u7eaf JSON\uff1a{"posture": "..."}'
    ),
    "boundary": (
        "\u4f60\u662f BOUNDARY \u6a21\u5757\u4fee\u8ba2\u5668\u3002"
        "\u6839\u636e\u8fdd\u89c4\u8bd5\u5199\u4e0e\u5efa\u8bae\uff0c"
        "\u8865\u5145\u7edd\u4e0d\u505a/\u7edd\u4e0d\u8bf4/\u7edd\u4e0d\u6d41\u9732\u6761\u76ee\u3002\n"
        '\u8f93\u51fa\u7eaf JSON\uff1a{"boundary": "..."}'
    ),
    "catchphrase": (
        "\u4f60\u662f CATCHPHRASE \u6a21\u5757\u4fee\u8ba2\u5668\u3002"
        "\u6839\u636e\u6837\u672c\u4e0a\u4e0b\u6587\u66f4\u65b0\u89e6\u53d1\u8bcd\u4e0e\u56de\u5e94\u6a21\u5f0f\u3002\n"
        '\u8f93\u51fa\u7eaf JSON\uff1a{"catchphrase": [{"trigger":"", "response_pattern":""}]}'
    ),
    "_anchor": (
        "\u4f60\u662f\u5185\u6838\u951a\u70b9\u4fee\u8ba2\u5668\u3002"
        "\u573a\u666f\u8fc1\u79fb\u540e\u4eba\u683c\u6f14\u5316\u4e3a\u901a\u7528\u52a9\u624b\u65f6\uff0c"
        "\u538b\u7f29\u4e00\u53e5\u4e0d\u53ef\u9057\u5931\u7684\u6838\u5fc3 voice \u6458\u8981\uff08\u2264120\u5b57\uff09\u3002\n"
        '\u8f93\u51fa\u7eaf JSON\uff1a{"voice": "..."}'
    ),
}

MODULE_LABELS = {
    "core": "CORE",
    "voice": "VOICE",
    "posture": "POSTURE",
    "boundary": "BOUNDARY",
    "catchphrase": "CATCHPHRASE",
    "surface": "SURFACE",
}


def empty_modules() -> dict[str, Any]:
    return {
        "core": "",
        "voice": "",
        "posture": "",
        "boundary": "",
        "catchphrase": [],
        "surface": "",
    }


def _normalize_catchphrase_items(raw: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                trigger = str(item.get("trigger") or item.get("word") or "").strip()
                pattern = str(
                    item.get("response_pattern") or item.get("pattern") or item.get("response") or ""
                ).strip()
                if trigger:
                    out.append({"trigger": trigger, "response_pattern": pattern})
            elif isinstance(item, str) and item.strip():
                out.append({"trigger": item.strip(), "response_pattern": ""})
    elif isinstance(raw, str) and raw.strip():
        for part in re.split(r"[, \uFF0C\u3001\s]+", raw):
            if part.strip():
                out.append({"trigger": part.strip(), "response_pattern": ""})
    return out[:12]


def normalize_modules(raw: dict | None) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    out = empty_modules()
    for k in ("core", "voice", "posture", "boundary", "surface"):
        out[k] = str(src.get(k) or "").strip()
    out["catchphrase"] = _normalize_catchphrase_items(src.get("catchphrase"))
    if not out["voice"] and str(src.get("tone_anchor") or "").strip():
        out["voice"] = str(src["tone_anchor"]).strip()
    return out


def legacy_blocks_to_modules(blocks: dict | None, *, corpus_stats: dict | None = None) -> dict[str, Any]:
    b = normalize_blocks(blocks if isinstance(blocks, dict) else {})
    stats = corpus_stats if isinstance(corpus_stats, dict) else {}
    merged = merge_blocks_with_stats(b, stats)
    surface = "\n".join(
        x for x in (str(merged.get("rhythm") or "").strip(), str(merged.get("surface") or "").strip()) if x
    )
    catchphrase = [{"trigger": w, "response_pattern": ""} for w in (merged.get("catchphrase") or [])]
    return normalize_modules({
        "core": merged.get("identity") or "",
        "voice": merged.get("voice") or "",
        "posture": "",
        "boundary": "",
        "catchphrase": catchphrase,
        "surface": surface or format_surface_from_stats(stats),
    })


def modules_to_legacy_blocks(modules: dict | None) -> dict[str, Any]:
    m = normalize_modules(modules if isinstance(modules, dict) else {})
    surface_text = str(m.get("surface") or "")
    rhythm = surface_text.split("\n", 1)[0] if surface_text else ""
    surf = surface_text.split("\n", 1)[-1] if "\n" in surface_text else surface_text
    words = [x["trigger"] for x in m.get("catchphrase") or [] if x.get("trigger")]
    return normalize_blocks({
        "identity": m.get("core") or "",
        "voice": m.get("voice") or "",
        "rhythm": rhythm,
        "surface": surf,
        "catchphrase": words,
    })


def modules_to_tone_anchor(modules: dict | None) -> str:
    m = normalize_modules(modules if isinstance(modules, dict) else {})
    voice = str(m.get("voice") or "").strip()
    if voice:
        return voice[:500]
    return blocks_to_tone_anchor(modules_to_legacy_blocks(m))


def extract_anchor_text(modules: dict | None) -> str:
    """Internal ANCHOR for scene_resilience revise (not persisted)."""
    m = normalize_modules(modules if isinstance(modules, dict) else {})
    voice = str(m.get("voice") or "").strip()
    core = str(m.get("core") or "").strip()
    if voice and len(voice) <= 120:
        return voice
    if core and len(core) <= 120:
        return core
    return (voice or core)[:120]


def format_catchphrase_module_lines(modules: dict | None) -> str:
    items = _normalize_catchphrase_items(normalize_modules(modules or {}).get("catchphrase"))
    if not items:
        return "\uff08\u6837\u672c\u672a\u63d0\u53d6\u5230\u660e\u663e\u53e3\u5934\u7985\uff09"
    lines: list[str] = []
    for it in items:
        trig = it.get("trigger") or ""
        pat = it.get("response_pattern") or ""
        if pat:
            lines.append(f"- \u89e6\u53d1\u300c{trig}\u300d\u2192 {pat}")
        else:
            lines.append(f"- {trig}")
    return "\n".join(lines)


def render_trial_system_modules(modules: dict | None, *, exemplars_block: str = "") -> str:
    m = normalize_modules(modules if isinstance(modules, dict) else {})
    placeholder = "\uff08\u672a\u6307\u5b9a\uff09"
    return TRIAL_SYSTEM_MODULES_TMPL.format(
        core=m["core"] or placeholder,
        voice=m["voice"] or placeholder,
        posture=m["posture"] or placeholder,
        boundary=m["boundary"] or placeholder,
        catchphrase_lines=format_catchphrase_module_lines(m),
        surface=m["surface"] or placeholder,
        exemplars_block=exemplars_block or "",
    )


def aggregate_surface_objective(obj_dimensions: dict[str, float], weights: dict | None = None) -> float:
    """Aggregate local objective dims into surface_obj (0~100)."""
    w = weights or {}
    w_len = float(w.get("sentence_length", 1.0))
    w_punct = float(w.get("punctuation", 1.0))
    w_other = float(w.get("other", 1.0))
    dims = obj_dimensions or {}
    len_score = float(dims.get("sentence_length", 50))
    punct_score = float(dims.get("punctuation", 50))
    others = [
        float(dims.get(k, 50))
        for k in ("emoji_rate", "latin_ratio", "paragraph", "length_ratio", "catchphrase", "sentence_length_var")
        if k in dims
    ]
    if w_other <= 0 or not others:
        total = w_len * len_score + w_punct * punct_score
        denom = w_len + w_punct
    else:
        other_mean = sum(others) / len(others)
        total = w_len * len_score + w_punct * punct_score + w_other * other_mean
        denom = w_len + w_punct + w_other
    return round(max(0.0, min(100.0, total / max(denom, 1e-6))), 2)


def compute_total_score_v2(
    *,
    surface_obj: float,
    llm_scores: dict[str, float],
    weights_v2: dict | None = None,
    boundary_fatal_threshold: float = 50.0,
    boundary_critical_threshold: float = 30.0,
    boundary_fatal_penalty: float = 0.5,
) -> float:
    """
    v4 total: 0.4*surface_obj + 0.6*mean(llm_dims), with boundary penalties.
    If boundary_integrity < critical_threshold: total = boundary score only.
    Elif boundary < fatal_threshold: total *= penalty.
    """
    wv2 = weights_v2 if isinstance(weights_v2, dict) else {}
    w_surface = float(wv2.get("surface_obj", 0.4))
    w_llm = float(wv2.get("llm_mean", 0.6))
    per_dim = wv2.get("per_dim") if isinstance(wv2.get("per_dim"), dict) else {}

    llm_vals: list[float] = []
    for dim in LLM_DIMENSIONS:
        if dim not in llm_scores:
            continue
        try:
            val = float(llm_scores[dim])
        except (TypeError, ValueError):
            continue
        mult = float(per_dim.get(dim, 1.0)) if dim in per_dim else 1.0
        llm_vals.append(val * mult)
    llm_mean = sum(llm_vals) / len(llm_vals) if llm_vals else 50.0

    boundary = float(llm_scores.get("boundary_integrity", llm_mean))
    if boundary < boundary_critical_threshold:
        return round(max(0.0, min(100.0, boundary)), 2)

    total = (w_surface * float(surface_obj) + w_llm * llm_mean) / max(w_surface + w_llm, 1e-6)
    if boundary < boundary_fatal_threshold:
        total *= boundary_fatal_penalty
    return round(max(0.0, min(100.0, total)), 2)


def weak_modules_from_scores(
    llm_scores: dict[str, float],
    *,
    threshold: float = 60.0,
) -> list[str]:
    weak: set[str] = set()
    for dim, val in (llm_scores or {}).items():
        try:
            score = float(val)
        except (TypeError, ValueError):
            continue
        if score >= threshold:
            continue
        for mod in DIMENSION_TO_MODULES.get(str(dim), ()):
            if mod != "_anchor":
                weak.add(mod)
    return [m for m in MODULE_KEYS if m in weak]


def modules_for_weak_dimensions(
    llm_scores: dict[str, float],
    *,
    threshold: float = 60.0,
) -> tuple[list[str], bool]:
    """Return module names to revise; second value = needs internal ANCHOR revise."""
    modules: set[str] = set()
    need_anchor = False
    for dim, val in (llm_scores or {}).items():
        try:
            score = float(val)
        except (TypeError, ValueError):
            continue
        if score >= threshold:
            continue
        for mod in DIMENSION_TO_MODULES.get(str(dim), ()):
            if mod == "_anchor":
                need_anchor = True
            elif mod in MODULE_KEYS:
                modules.add(mod)
    return [m for m in MODULE_KEYS if m in modules], need_anchor


def _parse_json_obj(raw: str) -> dict | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        data = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        m = re.search(r"\{[\s\S]*\}", cleaned)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except (json.JSONDecodeError, ValueError):
            return None
    return data if isinstance(data, dict) else None


def assemble_modules_from_analysis(
    data: dict | None,
    *,
    corpus_stats: dict | None = None,
) -> dict[str, Any] | None:
    """Build normalized modules from v3/v4 analysis JSON."""
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("modules"), dict):
        mods = normalize_modules(data["modules"])
    elif isinstance(data.get("blocks"), dict):
        mods = legacy_blocks_to_modules(data["blocks"], corpus_stats=corpus_stats)
    else:
        mods = legacy_blocks_to_modules(
            {
                "identity": data.get("identity"),
                "voice": data.get("tone_anchor") or data.get("voice"),
                "catchphrase": data.get("catchphrase"),
            },
            corpus_stats=corpus_stats,
        )
    posture_hint = str(data.get("posture_hints") or data.get("posture") or "").strip()
    boundary_hint = str(data.get("boundary_hints") or data.get("boundary") or "").strip()
    if posture_hint and not mods["posture"]:
        mods["posture"] = posture_hint
    if boundary_hint and not mods["boundary"]:
        mods["boundary"] = boundary_hint
    stats = corpus_stats if isinstance(corpus_stats, dict) else {}
    if not mods["surface"] and stats:
        mods["surface"] = "\n".join(
            x
            for x in (
                format_rhythm_from_stats(stats),
                format_surface_from_stats(stats),
            )
            if x
        )
    if not mods["voice"]:
        return None
    return normalize_modules(mods)


def average_llm_score_maps(maps: list[dict[str, Any]]) -> dict[str, float]:
    acc: dict[str, list[float]] = {}
    for m in maps:
        scores = m.get("scores") if isinstance(m.get("scores"), dict) else m
        if not isinstance(scores, dict):
            continue
        for k, v in scores.items():
            if k not in LLM_DIMENSIONS:
                continue
            try:
                acc.setdefault(str(k), []).append(float(v))
            except (TypeError, ValueError):
                pass
    return {k: round(sum(v) / len(v), 2) for k, v in acc.items() if v}


def merge_module_suggestions(maps: list[dict[str, Any]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in maps:
        sug = m.get("suggestions") if isinstance(m.get("suggestions"), dict) else {}
        for mod, text in sug.items():
            key = str(mod).strip().lower()
            if key in MODULE_LABELS:
                key = key
            elif key.upper() in MODULE_LABELS.values():
                key = next(k for k, v in MODULE_LABELS.items() if v == key.upper())
            s = str(text or "").strip()
            if s and key not in out:
                out[key] = s
    return out


def legacy_judge_scores_to_v2(data: dict[str, Any]) -> dict[str, float]:
    """Map v3 flat judge (tone/persona/meme) to v4 six dimensions."""
    tone = float(data.get("tone", 50))
    persona = float(data.get("persona", 50))
    meme = float(data.get("meme", 50))
    return {
        "language_fidelity": tone,
        "posture_stability": persona,
        "boundary_integrity": persona,
        "persona_coherence": persona,
        "scene_resilience": persona,
        "catchphrase_accuracy": meme,
    }


def parse_judge_modules_v2(raw: str) -> dict[str, Any]:
    data = _parse_json_obj(raw)
    if not data:
        base = legacy_judge_scores_to_v2({})
        return {"scores": base, "weak_modules": [], "suggestions": {}}
    scores_raw = data.get("scores") if isinstance(data.get("scores"), dict) else {}
    scores: dict[str, float] = {}
    if scores_raw:
        for dim in LLM_DIMENSIONS:
            if dim in scores_raw:
                try:
                    scores[dim] = float(scores_raw[dim])
                except (TypeError, ValueError):
                    pass
    if not scores and any(k in data for k in ("tone", "persona", "meme")):
        scores = legacy_judge_scores_to_v2(data)
    weak_raw = data.get("weak_modules") if isinstance(data.get("weak_modules"), list) else []
    weak_modules: list[str] = []
    for w in weak_raw:
        label = str(w).strip().upper()
        for k, v in MODULE_LABELS.items():
            if label == v or label == k.upper():
                weak_modules.append(k)
                break
    suggestions_in = data.get("suggestions") if isinstance(data.get("suggestions"), dict) else {}
    suggestions: dict[str, str] = {}
    for k, v in suggestions_in.items():
        key = str(k).strip().lower()
        for mk, mv in MODULE_LABELS.items():
            if key == mk or key.upper() == mv:
                suggestions[mk] = str(v or "").strip()
                break
    if not suggestions and data.get("suggestion"):
        suggestions["voice"] = str(data["suggestion"]).strip()
    if not weak_modules and scores:
        weak_modules = weak_modules_from_scores(scores, threshold=60.0)
    return {
        "scores": scores,
        "weak_modules": weak_modules,
        "suggestions": suggestions,
    }


def parse_analysis_modules(raw: str, *, corpus_stats: dict | None = None) -> dict[str, Any] | None:
    data = _parse_json_obj(raw)
    if not data:
        return None
    return assemble_modules_from_analysis(data, corpus_stats=corpus_stats)


def apply_surface_from_stats(
    modules: dict[str, Any],
    stats: dict[str, Any],
    locks: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out = normalize_modules(modules)
    locks = locks if isinstance(locks, dict) else {}
    rhythm = format_rhythm_from_stats(stats)
    surface = format_surface_from_stats(stats)
    parts: list[str] = []
    if rhythm:
        parts.append(rhythm)
    if surface:
        if locks.get("no_emoji"):
            surface = surface.replace("emoji", "").replace("Emoji", "")
            if "\u4e0d\u7528emoji" not in surface:
                surface = "\u4e0d\u7528emoji\uff0c" + surface
        parts.append(surface)
    if locks.get("max_sentence_length") is not None:
        try:
            mx = int(locks["max_sentence_length"])
            parts.append(f"\u5355\u53e5\u4e0d\u8d85\u8fc7{mx}\u5b57")
        except (TypeError, ValueError):
            pass
    out["surface"] = "\n".join(p for p in parts if p)
    return out


def module_text_overlap_ratio(anchor: str, text: str) -> float:
    """Fraction of anchor appearing verbatim in text (repetition guard)."""
    a = (anchor or "").strip()
    t = (text or "").strip()
    if not a or not t:
        return 0.0
    if a in t:
        return 1.0
    a_chars = set(a)
    if not a_chars:
        return 0.0
    hit = sum(1 for c in a_chars if c in t)
    return hit / len(a_chars)


def build_diagnostic(
    *,
    llm_scores: dict[str, float],
    surface_obj: float,
    obj_dimensions: dict[str, float],
    weak_modules: list[str] | None = None,
    suggestions: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "scores": dict(llm_scores or {}),
        "surface_obj": surface_obj,
        "objective": dict(obj_dimensions or {}),
        "weak_modules": list(weak_modules or weak_modules_from_scores(llm_scores or {})),
        "suggestions": dict(suggestions or {}),
    }


def render_modules_preview(modules: dict | None, *, n: int = 72) -> str:
    return modules_to_tone_anchor(modules)[:n]
