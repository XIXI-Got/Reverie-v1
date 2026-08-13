# -*- coding: utf-8 -*-
# ============================================================
# Module: Persona calibration blocks (persona_blocks.py) - v3 #37+
# Block schema, stats seeding, render, judge/revise helpers.
# Calibration module only; does not affect chat injection.
# ============================================================

from __future__ import annotations

import json
import re
from typing import Any

BLOCK_KEYS = ("identity", "voice", "rhythm", "surface", "catchphrase")

BLOCK_LLM_REVISABLE = ("identity", "voice", "catchphrase")
BLOCK_RULE_REVISABLE = ("rhythm", "surface")

BLOCK_DIMENSIONS: dict[str, tuple[str, ...]] = {
    "identity": ("persona",),
    "voice": ("tone", "meme"),
    "rhythm": ("sentence_length", "length_ratio", "sentence_length_var"),
    "surface": ("punctuation", "emoji_rate", "latin_ratio"),
    "catchphrase": ("catchphrase",),
}

STYLE_ANALYSIS_PROMPT_V2 = (
    "\u4f60\u662f\u4e00\u4e2a\u5bf9\u8bdd\u98ce\u683c\u5206\u6790\u5668\u3002"
    "\u6839\u636e\u7528\u6237\u63d0\u4f9b\u7684\u5bf9\u8bdd\u6837\u672c\uff08\u52a9\u624b\u4fa7\uff09\uff0c"
    "\u8f93\u51fa\u5206\u5757 persona \u63cf\u8ff0\u3002\n\n"
    "\u8f93\u51fa\u7eaf JSON\uff08\u65e0 markdown\uff09\uff1a\n"
    "{\n"
    '  "blocks": {\n'
    '    "identity": "20~60\u5b57\uff1a\u89d2\u8272\u8eab\u4efd\u4e0e\u5173\u7cfb\u57fa\u8c03",\n'
    '    "voice": "50~120\u5b57\uff1a\u8bed\u6c14\u3001\u4eba\u683c\u3001\u6897\u4e0e\u81ea\u5632\u4e60\u60ef",\n'
    '    "rhythm": "1~3\u53e5\u81ea\u7136\u8bed\u8a00\uff1a\u53e5\u957f\u3001\u6bb5\u6570\u3001\u56de\u590d\u957f\u5ea6\u4e60\u60ef",\n'
    '    "surface": "1~3\u53e5\u81ea\u7136\u8bed\u8a00\uff1a\u6807\u70b9\u3001emoji\u3001\u79f0\u547c\u4e60\u60ef",\n'
    '    "catchphrase": ["\u8bcd1", "\u8bcd2"]\n'
    "  }\n"
    "}\n\n"
    "\u53ea\u6839\u636e\u6837\u672c\u5f52\u7eb3\uff0c\u52ff\u7f16\u9020\u672a\u51fa\u73b0\u7684\u5267\u60c5\u3002"
    "catchphrase \u53d6\u6837\u672c\u4e2d\u53cd\u590d\u51fa\u73b0\u7684\u77ed\u8bcd\uff083~8\u4e2a\uff09\u3002"
)

TRIAL_SYSTEM_BLOCKS_TMPL = (
    "\u4f60\u662f\u4e00\u4e2a\u5bf9\u8bdd\u52a9\u624b\u3002"
    "\u8bf7\u4e25\u683c\u6309\u4e0b\u5217 persona \u5757\u56de\u590d\u7528\u6237\uff1b"
    "\u4e0d\u8981\u5f15\u7528\u8bb0\u5fc6\u6216\u65e7\u5267\u60c5\u3002\n\n"
    "\u3010\u8eab\u4efd\u3011\n{identity}\n\n"
    "\u3010\u8bed\u6c14\u3011\n{voice}\n\n"
    "\u3010\u8282\u594f\u3011\n{rhythm}\n\n"
    "\u3010\u8868\u5c42\u3011\n{surface}\n\n"
    "\u3010\u53e3\u5934\u7985\u3011\n{catchphrase_lines}{exemplars_block}\n"
    "\u53ea\u8f93\u51fa\u56de\u590d\u6b63\u6587\uff0c\u4e0d\u8981\u89e3\u91ca\u89c4\u5219\u3002"
)

JUDGE_PROMPT_BLOCKS = (
    "\u4f60\u662f\u98ce\u683c\u8bc4\u5ba1\u5458\u3002"
    "\u5bf9\u6bd4\u300c\u53c2\u8003\u56de\u590d\u300d\u4e0e\u300c\u8bd5\u5199\u56de\u590d\u300d\uff0c"
    "\u53ea\u6bd4\u8f83\u98ce\u683c\uff0c\u4e0d\u6bd4\u5185\u5bb9\u76f8\u5173\u6027\u3002\n\n"
    "\u8bf7\u5bf9\u6bcf\u4e2a block \u6253\u5206\uff080~100\uff09"
    "\u5e76\u7ed9\u4e00\u53e5\u4fee\u6539\u5efa\u8bae\uff08\u65e0\u53ef\u6539\u8fdb\u5219 suggestion \u4e3a\u7a7a\u5b57\u7b26\u4e32\uff09\u3002\n\n"
    "\u8f93\u51fa\u7eaf JSON\uff1a\n"
    "{\n"
    '  "voice": {"tone": 0, "meme": 0, "suggestion": ""},\n'
    '  "identity": {"persona": 0, "suggestion": ""},\n'
    '  "rhythm": {"sentence_length": 0, "length_ratio": 0, "suggestion": ""},\n'
    '  "surface": {"punctuation": 0, "emoji_rate": 0, "suggestion": ""},\n'
    '  "catchphrase": {"catchphrase": 0, "suggestion": ""}\n'
    "}"
)

REVISE_PROMPTS: dict[str, str] = {
    "voice": (
        "\u4f60\u662f\u8bed\u6c14\u4fee\u8ba2\u5668\u3002"
        "\u6839\u636e tone/meme \u5206\u6570\u4e0e\u5efa\u8bae\uff0c"
        "\u4fee\u8ba2 voice \u5757\uff0850~120\u5b57\uff09\u3002\n"
        '\u8f93\u51fa\u7eaf JSON\uff1a{"voice": "..."}'
    ),
    "identity": (
        "\u4f60\u662f\u8eab\u4efd\u5c42\u4fee\u8ba2\u5668\u3002"
        "\u6839\u636e persona \u5206\u6570\u4e0e\u5efa\u8bae\uff0c"
        "\u4fee\u8ba2 identity \u5757\uff0820~60\u5b57\uff09\u3002\n"
        '\u8f93\u51fa\u7eaf JSON\uff1a{"identity": "..."}'
    ),
    "catchphrase": (
        "\u4f60\u662f\u53e3\u5934\u7985\u4fee\u8ba2\u5668\u3002"
        "\u6839\u636e catchphrase \u5206\u6570\u4e0e\u5efa\u8bae\uff0c"
        "\u66f4\u65b0\u53e3\u5934\u7985\u5217\u8868\u3002\n"
        '\u8f93\u51fa\u7eaf JSON\uff1a{"catchphrase": ["\u8bcd1", "\u8bcd2"]}'
    ),
}

_CATCHPHRASE_SPLIT_RE = re.compile(r"[, \uFF0C\u3001\s]+")


def empty_blocks() -> dict[str, Any]:
    return {
        "identity": "",
        "voice": "",
        "rhythm": "",
        "surface": "",
        "catchphrase": [],
    }


def normalize_blocks(raw: dict | None) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    out = empty_blocks()
    for k in BLOCK_KEYS:
        if k == "catchphrase":
            val = src.get(k)
            if isinstance(val, list):
                out[k] = [str(x).strip() for x in val if str(x).strip()][:12]
            elif isinstance(val, str) and val.strip():
                out[k] = [x.strip() for x in _CATCHPHRASE_SPLIT_RE.split(val) if x.strip()][:12]
        else:
            out[k] = str(src.get(k) or "").strip()
    if not out["voice"] and str(src.get("tone_anchor") or "").strip():
        out["voice"] = str(src["tone_anchor"]).strip()
    return out


def legacy_to_blocks(
    *,
    tone_anchor: str = "",
    constraints: dict | None = None,
    traits: dict | None = None,
) -> dict[str, Any]:
    blocks = empty_blocks()
    blocks["voice"] = str(tone_anchor or "").strip()
    traits = traits if isinstance(traits, dict) else {}
    blocks["identity"] = str(traits.get("tone") or traits.get("persona") or "").strip()
    if isinstance(constraints, dict) and constraints:
        blocks["rhythm"] = format_rhythm_from_stats(constraints)
        blocks["surface"] = format_surface_from_stats(constraints)
        cw = constraints.get("common_words")
        if isinstance(cw, list):
            blocks["catchphrase"] = [str(x).strip() for x in cw if str(x).strip()][:12]
    cw2 = traits.get("common_words")
    if not blocks["catchphrase"] and isinstance(cw2, list):
        blocks["catchphrase"] = [str(x).strip() for x in cw2 if str(x).strip()][:12]
    return normalize_blocks(blocks)


def blocks_to_tone_anchor(blocks: dict | None) -> str:
    """Apply path (B): tone_anchor placeholder = voice block."""
    b = normalize_blocks(blocks if isinstance(blocks, dict) else {})
    return str(b.get("voice") or "").strip()[:500]


def render_blocks_preview(blocks: dict | None, *, n: int = 72) -> str:
    voice = blocks_to_tone_anchor(blocks)
    if len(voice) <= n:
        return voice
    return voice[: n - 1].rstrip() + "\u2026"


def format_rhythm_from_stats(stats: dict | None) -> str:
    stats = stats if isinstance(stats, dict) else {}
    sl = stats.get("sentence_length") if isinstance(stats.get("sentence_length"), dict) else {}
    target = sl.get("target")
    rng = sl.get("range") if isinstance(sl.get("range"), list) else []
    ps = str(stats.get("paragraph_style") or "").strip()
    if target is not None:
        lo = rng[0] if len(rng) >= 1 else max(4, int(target) - 8)
        hi = rng[1] if len(rng) >= 2 else int(target) + 12
        base = f"\u53e5\u957f\u7ea6{int(target)}\u5b57\uff08\u5e38\u89c1{lo}~{hi}\u5b57\uff09\uff0c\u56de\u590d\u901a\u5e382~4\u53e5"
    else:
        base = "\u56de\u590d\u901a\u5e382~4\u53e5\uff0c\u907f\u514d\u5927\u6bb5\u843d"
    if ps:
        return f"{base}\uff0c{ps}"
    return base + "\uff0c\u907f\u514d\u5927\u6bb5\u843d"


def format_surface_from_stats(stats: dict | None) -> str:
    stats = stats if isinstance(stats, dict) else {}
    punct = stats.get("punctuation") if isinstance(stats.get("punctuation"), dict) else {}
    bits: list[str] = []
    q = punct.get("question")
    if q is not None and float(q) > 0.08:
        bits.append("\u7231\u7528\u95ee\u53f7")
    elif q is not None and float(q) < 0.03:
        bits.append("\u5c11\u7528\u95ee\u53f7")
    ell = punct.get("ellipsis")
    if ell is not None and float(ell) > 0.05:
        bits.append("\u5e38\u7528\u7701\u7565\u53f7")
    excl = punct.get("exclamation")
    if excl is not None and float(excl) > 0.05:
        bits.append("\u611f\u53f9\u53f7\u504f\u591a")
    emoji = stats.get("emoji_rate")
    if emoji is not None:
        bits.append("\u4e0d\u7528emoji" if float(emoji) < 0.01 else "\u5076\u7528emoji")
    addr = str(stats.get("addressing") or "").strip()
    if addr:
        bits.append(f"\u79f0\u547c\uff1a{addr}")
    if not bits:
        return "\u6807\u70b9\u8282\u594f\u4e0e\u6837\u672c\u4fdd\u6301\u4e00\u81f4\uff0c\u5c11\u7528\u8868\u60c5\u7b26\u53f7"
    return "\uff0c".join(bits)


def merge_blocks_with_stats(blocks: dict | None, stats: dict | None) -> dict[str, Any]:
    out = normalize_blocks(blocks if isinstance(blocks, dict) else {})
    stats = stats if isinstance(stats, dict) else {}
    if not out["rhythm"]:
        out["rhythm"] = format_rhythm_from_stats(stats)
    if not out["surface"]:
        out["surface"] = format_surface_from_stats(stats)
    if not out["catchphrase"]:
        cw = stats.get("common_words")
        if isinstance(cw, list):
            out["catchphrase"] = [str(x).strip() for x in cw if str(x).strip()][:12]
    if not out["voice"]:
        return normalize_blocks(legacy_to_blocks(tone_anchor="", constraints=stats))
    return out


def stats_summary_for_analysis(stats: dict | None) -> str:
    stats = stats if isinstance(stats, dict) else {}
    return json.dumps(stats, ensure_ascii=False, indent=0)[:1200]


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


def parse_analysis_blocks(raw: str, *, corpus_stats: dict | None = None) -> dict[str, Any] | None:
    data = _parse_json_obj(raw)
    if not data:
        return None
    if isinstance(data.get("blocks"), dict):
        blocks = merge_blocks_with_stats(data["blocks"], corpus_stats)
        if blocks.get("voice"):
            return blocks
    tone = str(data.get("tone_anchor") or "").strip()
    if tone:
        constraints = data.get("constraints") if isinstance(data.get("constraints"), dict) else corpus_stats
        traits = data.get("traits") if isinstance(data.get("traits"), dict) else {}
        return merge_blocks_with_stats(
            legacy_to_blocks(tone_anchor=tone, constraints=constraints, traits=traits),
            corpus_stats,
        )
    return None


def get_block_dimension_scores(block_name: str, dimensions: dict[str, float]) -> dict[str, float]:
    keys = BLOCK_DIMENSIONS.get(block_name, ())
    out: dict[str, float] = {}
    for k in keys:
        if k in dimensions:
            try:
                out[k] = float(dimensions[k])
            except (TypeError, ValueError):
                pass
    return out


def block_min_score(block_name: str, dimensions: dict[str, float], default: float = 100.0) -> float:
    vals = list(get_block_dimension_scores(block_name, dimensions).values())
    return min(vals) if vals else default


def weak_block_names(dimensions: dict[str, float], *, threshold: float = 60.0) -> list[str]:
    weak: list[str] = []
    for name in BLOCK_KEYS:
        if block_min_score(name, dimensions, default=100.0) < threshold:
            weak.append(name)
    return weak


def block_suggestions_from_judge(judge_blocks: dict | None) -> dict[str, str]:
    out: dict[str, str] = {}
    jb = judge_blocks if isinstance(judge_blocks, dict) else {}
    for name in BLOCK_KEYS:
        chunk = jb.get(name)
        if isinstance(chunk, dict):
            s = str(chunk.get("suggestion") or "").strip()
            if s:
                out[name] = s
    return out


def flatten_judge_blocks(judge_blocks: dict | None, obj_dimensions: dict[str, float]) -> dict[str, float]:
    """Merge objective dims with block-judge LLM dims for scoring/display."""
    out = dict(obj_dimensions or {})
    jb = judge_blocks if isinstance(judge_blocks, dict) else {}
    mapping = [
        ("voice", "tone", "tone"),
        ("voice", "meme", "meme"),
        ("identity", "persona", "persona"),
        ("rhythm", "sentence_length", "sentence_length"),
        ("rhythm", "length_ratio", "length_ratio"),
        ("surface", "punctuation", "punctuation"),
        ("catchphrase", "catchphrase", "catchphrase"),
    ]
    for block, src_key, dst_key in mapping:
        chunk = jb.get(block)
        if isinstance(chunk, dict) and src_key in chunk:
            try:
                out[dst_key] = float(chunk[src_key])
            except (TypeError, ValueError):
                pass
    return out


def parse_judge_blocks(raw: str) -> dict[str, Any]:
    data = _parse_json_obj(raw)
    if not data:
        return {}
    out: dict[str, Any] = {}
    for name in BLOCK_KEYS:
        chunk = data.get(name)
        if isinstance(chunk, dict):
            out[name] = dict(chunk)
    if out:
        return out
    if any(k in data for k in ("tone", "persona", "meme")):
        return {
            "voice": {
                "tone": data.get("tone", 50),
                "meme": data.get("meme", 50),
                "suggestion": data.get("suggestion", ""),
            },
            "identity": {"persona": data.get("persona", 50), "suggestion": ""},
        }
    return {}


def format_catchphrase_lines(blocks: dict | None) -> str:
    b = normalize_blocks(blocks if isinstance(blocks, dict) else {})
    words = b.get("catchphrase") or []
    if not words:
        return "\uff08\u6837\u672c\u672a\u63d0\u53d6\u5230\u660e\u663e\u53e3\u5934\u7985\uff09"
    return "\u3001".join(str(w) for w in words if str(w).strip())


def render_trial_system(blocks: dict | None, *, exemplars_block: str = "") -> str:
    b = normalize_blocks(blocks if isinstance(blocks, dict) else {})
    return TRIAL_SYSTEM_BLOCKS_TMPL.format(
        identity=b["identity"] or "\uff08\u672a\u6307\u5b9a\uff09",
        voice=b["voice"] or "\uff08\u672a\u6307\u5b9a\uff09",
        rhythm=b["rhythm"] or "\uff08\u672a\u6307\u5b9a\uff09",
        surface=b["surface"] or "\uff08\u672a\u6307\u5b9a\uff09",
        catchphrase_lines=format_catchphrase_lines(b),
        exemplars_block=exemplars_block or "",
    )
