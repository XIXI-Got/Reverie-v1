# ============================================================
# Module: Persona style calibration loop (persona_calibration.py)
# Analyze -> trial write -> score -> revise -> pending_confirm -> apply
# ============================================================

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
from typing import Any

from memory_group_store import MemoryGroupStore, is_default_live_group, normalize_group_id
from persona_analyzer import (
    STYLE_ANALYSIS_PROMPT,
    _parse_style_json,
    analyze_conversation_style,
    build_sample_from_rounds,
    build_sample_from_text,
    build_style_profile,
    get_group_style_profile,
)
from persona_blocks import (
    legacy_to_blocks,
    merge_blocks_with_stats,
    normalize_blocks,
    stats_summary_for_analysis,
)
from persona_modules import (
    JUDGE_PROMPT_MODULES_V2,
    REVISE_MODULE_PROMPTS,
    STYLE_ANALYSIS_PROMPT_V3,
    aggregate_surface_objective,
    apply_surface_from_stats,
    assemble_modules_from_analysis,
    average_llm_score_maps,
    build_diagnostic,
    compute_total_score_v2,
    extract_anchor_text,
    legacy_blocks_to_modules,
    merge_module_suggestions,
    module_text_overlap_ratio,
    modules_for_weak_dimensions,
    modules_to_legacy_blocks,
    modules_to_tone_anchor,
    normalize_modules,
    parse_analysis_modules,
    parse_judge_modules_v2,
    render_modules_preview,
    render_trial_system_modules,
    weak_modules_from_scores,
    empty_modules,
)
from utils import now_iso

logger = logging.getLogger("reverie.persona.calibration")

MIN_ROUNDS_FOR_CALIBRATION = 5

TRIAL_SYSTEM_TMPL = """你是一个对话助手。请严格按下列语气锚点回复用户；不要引用记忆或旧剧情。

【语气锚点】
{anchor}
{constraints_block}{exemplars_block}
只输出回复正文，不要解释规则。"""

JUDGE_PROMPT = """你是风格评审员。对比「参考回复」与「试写回复」，只比较语气、人格、用词习惯与节奏，不比内容相关性；参考回复仅作风格参照。

从语气/人格/梗与自嘲三个维度打 0~100 分，并给一句具体修改建议。

输出纯 JSON：
{
  "tone": 0,
  "persona": 0,
  "meme": 0,
  "suggestion": "一句具体修改建议"
}"""

JUDGE_PROMPT_CORPUS = """你是风格评审员。对比「参考语料摘录」与「试写回复」，只比较语气、人格与用词习惯，不比内容相关性。

输出纯 JSON：
{
  "tone": 0,
  "persona": 0,
  "meme": 0,
  "suggestion": "一句具体修改建议"
}"""

_BUILTIN_PROBE_PROMPTS = (
    "最近怎么样？",
    "聊聊你对朋友的看法。",
    "如果今天可以偷懒，你会做什么？",
    "说说你最近在想的一件事。",
    "周末有什么打算？",
)

REVISE_PROMPT = """你是风格锚点修订器。根据草稿锚点、各维度差距与对比样例，产出修订版。

输出纯 JSON：
{
  "tone_anchor": "50~120字中文语气锚点",
  "constraints": {
    "sentence_length": {"target": 18, "range": [8, 32]},
    "punctuation": {"question": 0.15, "exclamation": 0.02, "ellipsis": 0.08},
    "emoji_rate": 0.0,
    "addressing": "不称呼",
    "common_words": ["词1", "词2"],
    "paragraph_style": "短段，1~3 句"
  },
  "traits": {}
}"""

_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F9FF"
    "\U00002600-\U000027BF"
    "\U0001F600-\U0001F64F"
    "]+",
    flags=re.UNICODE,
)
_SENT_SPLIT = re.compile(r"(?<=[。！？!?…])\s*|\n+")
_WORD_RE = re.compile(r"[A-Za-z]+|[\u4e00-\u9fff]+")


def calibration_cfg(config: dict) -> dict:
    persona = config.get("persona") or {}
    raw = persona.get("calibration") if isinstance(persona, dict) else {}
    return raw if isinstance(raw, dict) else {}


def min_score_to_apply(cfg_or_config: dict, *, from_persona_root: bool = False) -> float:
    """Resolve min_score_to_apply; explicit 0 must mean 'never block auto-apply'."""
    cfg = cfg_or_config
    if from_persona_root:
        cfg = calibration_cfg(cfg_or_config)
    raw = cfg.get("min_score_to_apply")
    if raw is None:
        return 70.0
    return float(raw)


def calibration_enabled(config: dict) -> bool:
    return bool(calibration_cfg(config).get("enabled", True))


def exemplars_in_trial_count(config: dict) -> int:
    raw = calibration_cfg(config).get("exemplars_in_trial")
    if raw is None:
        return 3
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 3


def explore_candidates_count(config: dict) -> int:
    raw = calibration_cfg(config).get("explore_candidates")
    if raw is None:
        return 3
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 3


def revise_threshold(config: dict) -> float:
    raw = calibration_cfg(config).get("revise_threshold")
    if raw is None:
        return 60.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 60.0


def weights_v2_cfg(config: dict) -> dict:
    raw = calibration_cfg(config).get("weights_v2")
    return raw if isinstance(raw, dict) else {}


def boundary_thresholds(config: dict) -> tuple[float, float, float]:
    cfg = calibration_cfg(config)
    fatal = float(cfg.get("boundary_fatal_threshold", 50) or 50)
    critical = float(cfg.get("boundary_critical_threshold", 30) or 30)
    penalty = float(cfg.get("boundary_fatal_penalty", 0.5) or 0.5)
    return fatal, critical, penalty


def surface_locks_cfg(config: dict) -> dict:
    raw = calibration_cfg(config).get("surface_locks")
    return raw if isinstance(raw, dict) else {}


def history_limit(config: dict) -> int:
    try:
        return max(1, int(calibration_cfg(config).get("history_limit", 10) or 10))
    except (TypeError, ValueError):
        return 10


def compute_sample_hash(*, text: str = "", rounds: list[dict] | None = None) -> str:
    parts: list[str] = []
    if (text or "").strip():
        parts.append(text.strip())
    for r in rounds or []:
        if isinstance(r, dict):
            parts.append(str(r.get("user") or ""))
            parts.append(str(r.get("assistant") or ""))
    blob = "\n".join(parts).encode("utf-8")
    return hashlib.sha1(blob).hexdigest()[:12]


def select_style_exemplars(
    texts: list[str],
    *,
    count: int = 3,
    max_len: int = 160,
) -> list[str]:
    """Pick short/mid/long dispersed exemplars from training texts."""
    usable = [str(t).strip() for t in (texts or []) if str(t).strip()]
    if not usable or count <= 0:
        return []
    if len(usable) <= count:
        return [_truncate_exemplar(t, max_len) for t in usable]
    ranked = sorted(usable, key=len)
    n = len(ranked)
    if count == 1:
        picks = [ranked[n // 2]]
    elif count == 2:
        picks = [ranked[0], ranked[-1]]
    else:
        idx = [0, n // 2, n - 1]
        picks = [ranked[i] for i in idx[:count]]
    out: list[str] = []
    seen: set[str] = set()
    for p in picks:
        s = _truncate_exemplar(p, max_len)
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    for t in ranked:
        if len(out) >= count:
            break
        s = _truncate_exemplar(t, max_len)
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out[:count]


def _truncate_exemplar(text: str, max_len: int) -> str:
    s = (text or "").strip()
    if len(s) <= max_len:
        return s
    return s[: max(0, max_len - 1)].rstrip() + "\u2026"


def _format_exemplars_block(exemplars: list[str] | None) -> str:
    rows = [str(x).strip() for x in (exemplars or []) if str(x).strip()]
    if not rows:
        return ""
    lines = [
        "\n\u3010\u98ce\u683c\u4f8b\u53e5\u3011",
        "\u4ee5\u4e0b\u662f\u8be5\u4eba\u8bbe\u7684\u771f\u5b9e\u8bf4\u8bdd\u4f8b\u53e5\uff0c"
        "\u6a21\u4eff\u5176\u8bed\u6c14\u3001\u7528\u8bcd\u3001\u8282\u594f\uff0c\u4f46\u4e0d\u8981\u590d\u8ff0\u5185\u5bb9\uff1a",
    ]
    for i, row in enumerate(rows, 1):
        lines.append(f"{i}. {row}")
    return "\n" + "\n".join(lines)


def best_history_score(history: list[dict] | None) -> float | None:
    scores: list[float] = []
    for row in history or []:
        if not isinstance(row, dict):
            continue
        try:
            scores.append(float(row.get("score")))
        except (TypeError, ValueError):
            continue
    return max(scores) if scores else None


def compute_history_gaps(dimensions: dict | None, *, target: float = 70.0) -> dict[str, float]:
    gaps: dict[str, float] = {}
    for k, v in (dimensions or {}).items():
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if fv < target:
            gaps[str(k)] = round(target - fv, 2)
    return gaps


def append_calibration_history(
    existing_history: list[dict] | None,
    entry: dict,
    *,
    limit: int = 10,
) -> list[dict]:
    hist = [dict(x) for x in (existing_history or []) if isinstance(x, dict)]
    hist.append(entry)
    if len(hist) > limit:
        hist = hist[-limit:]
    return hist


def _resolve_strategy(strategy: str | None, *, has_history: bool) -> str:
    s = (strategy or "").strip().lower()
    if s in ("fresh", "continue"):
        return s
    return "continue" if has_history else "fresh"


def _anchor_preview(anchor: str, *, n: int = 72) -> str:
    a = (anchor or "").strip()
    if len(a) <= n:
        return a
    return a[: n - 1].rstrip() + "\u2026"


def _usable_rounds(rounds: list[dict] | None) -> list[dict]:
    out: list[dict] = []
    for r in rounds or []:
        if not isinstance(r, dict):
            continue
        u = str(r.get("user") or "").strip()
        a = str(r.get("assistant") or "").strip()
        if u and a:
            out.append({"user": u, "assistant": a})
    return out


def split_train_holdout(
    rounds: list[dict],
    holdout_n: int = 3,
    *,
    min_rounds: int = MIN_ROUNDS_FOR_CALIBRATION,
) -> tuple[list[dict], list[dict], str | None]:
    """Split rounds into train / holdout. Holdout is never used in analysis."""
    usable = _usable_rounds(rounds)
    n = len(usable)
    if n < min_rounds:
        return [], [], f"样本不足 {min_rounds} 轮（当前 {n}），跳过校准"
    holdout_n = max(1, min(int(holdout_n), n // 2))
    train = usable[:-holdout_n]
    holdout = usable[-holdout_n:]
    if len(train) < 2:
        return [], [], f"切分后训练集过短（train={len(train)}），跳过校准"
    return train, holdout, None


def _sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENT_SPLIT.split(text or "") if p and p.strip()]
    return parts or ([text.strip()] if (text or "").strip() else [])


def compute_text_metrics(text: str) -> dict[str, float]:
    """Deterministic style metrics for a reply (offline-safe)."""
    raw = text or ""
    chars = max(1, len(raw))
    sents = _sentences(raw)
    lengths = [len(s) for s in sents] or [0]
    mean_len = sum(lengths) / len(lengths)
    var_len = sum((x - mean_len) ** 2 for x in lengths) / len(lengths)
    per_100 = 100.0 / chars
    paras = [p for p in re.split(r"\n+", raw) if p.strip()] or ([raw] if raw.strip() else [])
    sents_per_para = len(sents) / max(1, len(paras))
    latin = len(re.findall(r"[A-Za-z]", raw))
    cjk = len(re.findall(r"[\u4e00-\u9fff]", raw))
    mix = latin / max(1, latin + cjk)
    emoji_chars = sum(len(m.group(0)) for m in _EMOJI_RE.finditer(raw))
    return {
        "mean_sentence_length": float(mean_len),
        "sentence_length_var": float(var_len),
        "question_per_100": raw.count("？") * per_100 + raw.count("?") * per_100,
        "exclamation_per_100": raw.count("！") * per_100 + raw.count("!") * per_100,
        "ellipsis_per_100": (raw.count("…") + raw.count("...")) * per_100,
        "period_per_100": (raw.count("。") + raw.count(".")) * per_100,
        "emoji_rate": emoji_chars / chars,
        "latin_ratio": float(mix),
        "paragraph_count": float(len(paras)),
        "sents_per_paragraph": float(sents_per_para),
        "char_count": float(len(raw)),
    }


def _rel_score(a: float, b: float, *, soft: float = 0.25) -> float:
    """Map relative deviation to 0~100 (identical -> 100)."""
    denom = max(abs(a), abs(b), 1e-6)
    dev = abs(a - b) / denom
    return float(max(0.0, min(100.0, 100.0 * math.exp(-dev / soft))))


def catchphrase_hit_rate(text: str, words: list[str] | None) -> float:
    if not words:
        return 1.0
    raw = text or ""
    hits = sum(1 for w in words if w and w in raw)
    return hits / max(1, len(words))


def derive_constraints_from_texts(assistant_texts: list[str]) -> dict[str, Any]:
    """Heuristic constraints from assistant samples (no LLM)."""
    texts = [t for t in assistant_texts if (t or "").strip()]
    if not texts:
        return {}
    metrics = [compute_text_metrics(t) for t in texts]
    mean_len = sum(m["mean_sentence_length"] for m in metrics) / len(metrics)
    q = sum(m["question_per_100"] for m in metrics) / len(metrics) / 100.0
    excl = sum(m["exclamation_per_100"] for m in metrics) / len(metrics) / 100.0
    ell = sum(m["ellipsis_per_100"] for m in metrics) / len(metrics) / 100.0
    emoji = sum(m["emoji_rate"] for m in metrics) / len(metrics)
    # frequent short tokens as catchphrases
    bag: dict[str, int] = {}
    for t in texts:
        for tok in _WORD_RE.findall(t):
            if 1 <= len(tok) <= 4:
                bag[tok] = bag.get(tok, 0) + 1
    common = [w for w, _ in sorted(bag.items(), key=lambda x: (-x[1], x[0])) if _ >= 2][:8]
    lo = max(4, int(mean_len * 0.45))
    hi = max(lo + 4, int(mean_len * 1.8))
    return {
        "sentence_length": {"target": int(round(mean_len)), "range": [lo, hi]},
        "punctuation": {
            "question": round(q, 3),
            "exclamation": round(excl, 3),
            "ellipsis": round(ell, 3),
        },
        "emoji_rate": round(emoji, 4),
        "addressing": "不称呼",
        "common_words": common,
        "paragraph_style": "短段，1~3 句" if mean_len < 40 else "中等段落",
    }


def compress_constraints(constraints: dict | None, *, max_items: int = 3) -> str:
    """Short bullet list for system prompt injection."""
    if not isinstance(constraints, dict) or not constraints:
        return ""
    lines: list[str] = []
    sl = constraints.get("sentence_length")
    if isinstance(sl, dict) and sl.get("target") is not None:
        rng = sl.get("range") or []
        lines.append(f"句长约 {sl.get('target')} 字" + (f"（{rng[0]}~{rng[1]}）" if len(rng) >= 2 else ""))
    punct = constraints.get("punctuation")
    if isinstance(punct, dict):
        bits = []
        if punct.get("question"):
            bits.append(f"问号倾向 {punct['question']}")
        if punct.get("ellipsis"):
            bits.append(f"省略号倾向 {punct['ellipsis']}")
        if bits:
            lines.append("；".join(bits))
    cw = constraints.get("common_words")
    if isinstance(cw, list) and cw:
        lines.append("口头禅：" + "、".join(str(x) for x in cw[:5] if str(x).strip()))
    addr = str(constraints.get("addressing") or "").strip()
    if addr:
        lines.append(f"称呼：{addr}")
    ps = str(constraints.get("paragraph_style") or "").strip()
    if ps:
        lines.append(ps)
    if not lines:
        return ""
    picked = lines[:max_items]
    return "【表达约束】\n" + "\n".join(f"- {x}" for x in picked)


def score_objective(
    trial: str,
    reference: str,
    constraints: dict | None = None,
    weights: dict | None = None,
) -> tuple[float, dict[str, float]]:
    """Objective similarity score 0~100 + dimension map."""
    tw = weights or {}
    w_len = float(tw.get("sentence_length", 1.0))
    w_punct = float(tw.get("punctuation", 1.0))
    w_other = float(tw.get("other", 1.0))

    mt = compute_text_metrics(trial)
    mr = compute_text_metrics(reference)
    dims: dict[str, float] = {}
    dims["sentence_length"] = _rel_score(mt["mean_sentence_length"], mr["mean_sentence_length"])
    dims["sentence_length_var"] = _rel_score(mt["sentence_length_var"], mr["sentence_length_var"], soft=0.4)
    dims["punctuation"] = (
        _rel_score(mt["question_per_100"], mr["question_per_100"])
        + _rel_score(mt["exclamation_per_100"], mr["exclamation_per_100"])
        + _rel_score(mt["ellipsis_per_100"], mr["ellipsis_per_100"])
        + _rel_score(mt["period_per_100"], mr["period_per_100"])
    ) / 4.0
    dims["emoji_rate"] = _rel_score(mt["emoji_rate"], mr["emoji_rate"], soft=0.35)
    dims["latin_ratio"] = _rel_score(mt["latin_ratio"], mr["latin_ratio"], soft=0.35)
    dims["paragraph"] = (
        _rel_score(mt["paragraph_count"], mr["paragraph_count"], soft=0.5)
        + _rel_score(mt["sents_per_paragraph"], mr["sents_per_paragraph"], soft=0.5)
    ) / 2.0
    dims["length_ratio"] = _rel_score(mt["char_count"], mr["char_count"], soft=0.35)

    words = None
    if isinstance(constraints, dict):
        cw = constraints.get("common_words")
        if isinstance(cw, list):
            words = [str(x) for x in cw if str(x).strip()]
    # Prefer catchphrases appearing in reference; score how well trial hits them
    ref_words = words or []
    if ref_words:
        dims["catchphrase"] = 100.0 * catchphrase_hit_rate(trial, ref_words)
    else:
        dims["catchphrase"] = 100.0

    # Optional: soft pull toward constraint targets
    if isinstance(constraints, dict):
        sl = constraints.get("sentence_length")
        if isinstance(sl, dict) and sl.get("target") is not None:
            dims["sentence_length"] = (
                dims["sentence_length"] + _rel_score(mt["mean_sentence_length"], float(sl["target"]))
            ) / 2.0

    weighted = (
        w_len * dims["sentence_length"]
        + w_punct * dims["punctuation"]
        + w_other * (
            dims["emoji_rate"]
            + dims["latin_ratio"]
            + dims["paragraph"]
            + dims["length_ratio"]
            + dims["catchphrase"]
            + dims["sentence_length_var"]
        )
        / 6.0
    )
    denom = w_len + w_punct + w_other
    overall = weighted / max(denom, 1e-6)
    return float(max(0.0, min(100.0, overall))), {k: round(v, 2) for k, v in dims.items()}


def _avg_text_metrics(texts: list[str]) -> dict[str, float]:
    usable = [t for t in texts if (t or "").strip()]
    if not usable:
        return compute_text_metrics("")
    metrics = [compute_text_metrics(t) for t in usable]
    keys = metrics[0].keys()
    return {k: sum(m[k] for m in metrics) / len(metrics) for k in keys}


def score_objective_corpus(
    trial: str,
    holdout_segments: list[str],
    constraints: dict | None = None,
    weights: dict | None = None,
) -> tuple[float, dict[str, float]]:
    """Objective style score vs mean metrics of holdout corpus segments."""
    tw = weights or {}
    w_len = float(tw.get("sentence_length", 1.0))
    w_punct = float(tw.get("punctuation", 1.0))
    w_other = float(tw.get("other", 0.0))

    mt = compute_text_metrics(trial)
    mr = _avg_text_metrics(holdout_segments)
    dims: dict[str, float] = {}
    dims["sentence_length"] = _rel_score(mt["mean_sentence_length"], mr["mean_sentence_length"])
    dims["sentence_length_var"] = _rel_score(mt["sentence_length_var"], mr["sentence_length_var"], soft=0.4)
    dims["punctuation"] = (
        _rel_score(mt["question_per_100"], mr["question_per_100"])
        + _rel_score(mt["exclamation_per_100"], mr["exclamation_per_100"])
        + _rel_score(mt["ellipsis_per_100"], mr["ellipsis_per_100"])
        + _rel_score(mt["period_per_100"], mr["period_per_100"])
    ) / 4.0
    dims["emoji_rate"] = _rel_score(mt["emoji_rate"], mr["emoji_rate"], soft=0.35)
    dims["latin_ratio"] = _rel_score(mt["latin_ratio"], mr["latin_ratio"], soft=0.35)
    dims["length_ratio"] = _rel_score(mt["char_count"], mr["char_count"], soft=0.35)

    words = None
    if isinstance(constraints, dict):
        cw = constraints.get("common_words")
        if isinstance(cw, list):
            words = [str(x) for x in cw if str(x).strip()]
    if words:
        dims["catchphrase"] = 100.0 * catchphrase_hit_rate(trial, words)
    else:
        dims["catchphrase"] = 100.0

    if isinstance(constraints, dict):
        sl = constraints.get("sentence_length")
        if isinstance(sl, dict) and sl.get("target") is not None:
            dims["sentence_length"] = (
                dims["sentence_length"] + _rel_score(mt["mean_sentence_length"], float(sl["target"]))
            ) / 2.0

    if w_other <= 0:
        weighted = w_len * dims["sentence_length"] + w_punct * dims["punctuation"]
        denom = w_len + w_punct
    else:
        weighted = (
            w_len * dims["sentence_length"]
            + w_punct * dims["punctuation"]
            + w_other * (
                dims["emoji_rate"]
                + dims["latin_ratio"]
                + dims["length_ratio"]
                + dims["catchphrase"]
                + dims["sentence_length_var"]
            )
            / 5.0
        )
        denom = w_len + w_punct + w_other
    overall = weighted / max(denom, 1e-6)
    return float(max(0.0, min(100.0, overall))), {k: round(v, 2) for k, v in dims.items()}


def split_corpus_train_holdout(
    segments: list[str],
    *,
    min_segments: int = 6,
    min_chars: int = 200,
) -> tuple[list[str], list[str], str | None]:
    usable = [str(s).strip() for s in (segments or []) if str(s).strip()]
    n = len(usable)
    total = sum(len(s) for s in usable)
    if n < min_segments or total < min_chars:
        return [], [], f"语料不足：至少 {min_segments} 段且 {min_chars} 字（当前 {n} 段 / {total} 字）"
    holdout_n = max(2, min(5, n // 4))
    if n - holdout_n < 2:
        holdout_n = max(1, n // 3)
    train = usable[:-holdout_n]
    holdout = usable[-holdout_n:]
    if len(train) < 2:
        return [], [], "切分后训练语料过短，跳过校准"
    return train, holdout, None


def _parse_judge_json(raw: str) -> dict[str, Any]:
    cleaned = (raw or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    data = None
    try:
        data = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        m = re.search(r"\{[\s\S]*\}", cleaned)
        if m:
            try:
                data = json.loads(m.group(0))
            except (json.JSONDecodeError, ValueError):
                data = None
    if not isinstance(data, dict):
        return {"tone": 50, "persona": 50, "meme": 50, "suggestion": "评审解析失败，保持锚点微调句长与口头禅。"}
    def _score(key: str) -> float:
        try:
            return float(max(0, min(100, float(data.get(key, 50)))))
        except (TypeError, ValueError):
            return 50.0
    return {
        "tone": _score("tone"),
        "persona": _score("persona"),
        "meme": _score("meme"),
        "suggestion": str(data.get("suggestion") or "").strip() or "微调语气与句长。",
    }


def _merge_constraints(base: dict | None, override: dict | None) -> dict:
    out = dict(base or {})
    if isinstance(override, dict):
        out.update(override)
    return out


async def _llm_chat(dehydrator, *, system: str, user: str, temperature: float = 0.3, max_tokens: int = 512) -> str:
    if not dehydrator or not getattr(dehydrator, "api_available", False) or not getattr(dehydrator, "client", None):
        return ""
    response = await dehydrator.client.chat.completions.create(
        model=dehydrator.model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=min(max_tokens, int(getattr(dehydrator, "max_tokens", 1024) or 1024)),
        temperature=temperature,
    )
    if not response.choices:
        return ""
    return (response.choices[0].message.content or "").strip()


def _candidate_from_draft(draft: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Normalize candidate to modules + corpus_stats + traits."""
    stats = draft.get("corpus_stats") if isinstance(draft.get("corpus_stats"), dict) else {}
    if not stats and isinstance(draft.get("constraints"), dict):
        stats = draft["constraints"]
    traits = draft.get("traits") if isinstance(draft.get("traits"), dict) else {}
    if isinstance(draft.get("modules"), dict):
        return normalize_modules(draft["modules"]), stats, traits
    if isinstance(draft.get("blocks"), dict):
        return legacy_blocks_to_modules(draft["blocks"], corpus_stats=stats), stats, traits
    tone = str(draft.get("tone_anchor") or "").strip()
    cons = draft.get("constraints") if isinstance(draft.get("constraints"), dict) else {}
    return legacy_blocks_to_modules(
        legacy_to_blocks(tone_anchor=tone, constraints=cons, traits=traits),
        corpus_stats=cons or stats,
    ), cons or stats, traits


def _draft_payload_from_modules(
    modules: dict[str, Any],
    corpus_stats: dict[str, Any],
    traits: dict[str, Any],
    *,
    label: str = "",
    from_history: bool = False,
) -> dict[str, Any]:
    mods = normalize_modules(modules)
    stats = dict(corpus_stats or {})
    return {
        "label": label,
        "modules": mods,
        "blocks": modules_to_legacy_blocks(mods),
        "corpus_stats": stats,
        "traits": dict(traits or {}),
        "tone_anchor": modules_to_tone_anchor(mods),
        "constraints": stats,
        "from_history": from_history,
    }


async def _trial_reply(
    dehydrator,
    *,
    user_q: str,
    modules: dict | None = None,
    blocks: dict | None = None,
    tone_anchor: str = "",
    constraints: dict | None = None,
    exemplars: list[str] | None = None,
) -> str:
    if modules is None:
        if blocks is not None:
            modules = legacy_blocks_to_modules(blocks, corpus_stats=constraints)
        else:
            modules = legacy_blocks_to_modules(
                legacy_to_blocks(tone_anchor=tone_anchor, constraints=constraints),
                corpus_stats=constraints,
            )
    ex_block = _format_exemplars_block(exemplars)
    system = render_trial_system_modules(modules, exemplars_block=ex_block)
    return await _llm_chat(dehydrator, system=system, user=user_q, temperature=0.5, max_tokens=400)


async def _judge_pair(dehydrator, *, user_q: str, reference: str, trial: str) -> dict[str, Any]:
    user = f"\u7528\u6237\u63d0\u95ee\uff1a{user_q}\n\n\u53c2\u8003\u56de\u590d\uff1a{reference}\n\n\u8bd5\u5199\u56de\u590d\uff1a{trial}"
    raw = await _llm_chat(dehydrator, system=JUDGE_PROMPT_MODULES_V2, user=user, temperature=0.1, max_tokens=512)
    if not raw:
        return parse_judge_modules_v2("")
    return parse_judge_modules_v2(raw)


async def _judge_corpus(dehydrator, *, excerpts: list[str], trial: str) -> dict[str, Any]:
    excerpt_text = "\n---\n".join(str(x).strip() for x in (excerpts or [])[:3] if str(x).strip())
    user = f"\u53c2\u8003\u8bed\u6599\u6458\u5f55\uff1a\n{excerpt_text}\n\n\u8bd5\u5199\u56de\u590d\uff1a\n{trial}"
    raw = await _llm_chat(dehydrator, system=JUDGE_PROMPT_MODULES_V2, user=user, temperature=0.1, max_tokens=512)
    if not raw:
        return parse_judge_modules_v2("")
    return parse_judge_modules_v2(raw)


async def _resolve_probe_prompts(
    dehydrator,
    config: dict,
    *,
    train_text: str,
    count: int,
) -> list[str]:
    corpus_cfg = (calibration_cfg(config).get("corpus") or {}) if isinstance(calibration_cfg(config), dict) else {}
    if not isinstance(corpus_cfg, dict):
        corpus_cfg = {}
    configured = corpus_cfg.get("probe_prompts") or []
    out = [str(x).strip() for x in configured if str(x).strip()]
    if out:
        return out[: max(1, count)]
    if dehydrator and getattr(dehydrator, "api_available", False):
        prompt = (
            "从下列语料主题生成若干中性中文聊天提问，用于测试写作风格。"
            "只输出 JSON 数组，如 [\"问题1\", \"问题2\"]。\n\n"
            f"{train_text[:1200]}"
        )
        raw = await _llm_chat(dehydrator, system="你是提问生成器。", user=prompt, temperature=0.4, max_tokens=256)
        if raw:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            try:
                data = json.loads(cleaned)
                if isinstance(data, list):
                    llm_out = [str(x).strip() for x in data if str(x).strip()]
                    if llm_out:
                        return llm_out[: max(1, count)]
            except (json.JSONDecodeError, ValueError):
                pass
    return list(_BUILTIN_PROBE_PROMPTS[: max(1, count)])


def _parse_revise_field(raw: str) -> dict[str, Any] | None:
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


async def revise_modules(
    dehydrator,
    config: dict,
    *,
    modules: dict[str, Any],
    corpus_stats: dict[str, Any],
    traits: dict[str, Any],
    llm_scores: dict[str, float],
    samples: list[dict],
    judge_result: dict[str, Any] | None = None,
    threshold: float = 60.0,
    history_gaps: dict[str, float] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Revise weak modules: rules for SURFACE, LLM for others."""
    before = normalize_modules(modules)
    anchor_before = extract_anchor_text(before)
    out = normalize_modules(modules)
    stats = dict(corpus_stats or {})
    tr = dict(traits or {})
    locks = surface_locks_cfg(config)
    weak_list = list((judge_result or {}).get("weak_modules") or [])
    need_anchor = False
    if not weak_list:
        weak_list, need_anchor = modules_for_weak_dimensions(llm_scores, threshold=threshold)
    else:
        _, need_anchor = modules_for_weak_dimensions(llm_scores, threshold=threshold)
    suggestions = (judge_result or {}).get("suggestions") if isinstance((judge_result or {}).get("suggestions"), dict) else {}
    if not suggestions and judge_result:
        suggestions = merge_module_suggestions([judge_result])

    if "surface" in weak_list:
        out = apply_surface_from_stats(out, stats, locks)

    async def _revise_llm_module(name: str) -> None:
        prompt = REVISE_MODULE_PROMPTS.get(name)
        if not prompt:
            return
        payload: dict[str, Any] = {
            "modules": out,
            "corpus_stats": stats,
            "scores": llm_scores,
            "suggestion": suggestions.get(name, ""),
            "samples": samples[:3],
            "dialogue_excerpts": [
                {"user": s.get("user"), "reference": s.get("reference"), "trial": s.get("trial")}
                for s in samples[:3]
                if isinstance(s, dict)
            ],
        }
        if history_gaps:
            payload["history_gaps"] = history_gaps
        raw = await _llm_chat(
            dehydrator,
            system=prompt,
            user=json.dumps(payload, ensure_ascii=False),
            temperature=0.25,
            max_tokens=500,
        )
        data = _parse_revise_field(raw or "")
        if not isinstance(data, dict):
            return
        if name == "catchphrase" and data.get("catchphrase"):
            out["catchphrase"] = normalize_modules({"catchphrase": data["catchphrase"]})["catchphrase"]
        elif name == "_anchor" and data.get("voice"):
            out["voice"] = str(data["voice"]).strip()
        elif data.get(name):
            out[name] = str(data[name]).strip() if name != "catchphrase" else out.get(name)

    llm_names = [n for n in weak_list if n in REVISE_MODULE_PROMPTS and n != "surface"]
    if need_anchor and "_anchor" not in llm_names:
        llm_names.append("_anchor")
    if llm_names:
        await asyncio.gather(*[_revise_llm_module(n) for n in llm_names])

    out = normalize_modules(out)
    overlap = max(
        module_text_overlap_ratio(anchor_before, str(out.get("voice") or "")),
        module_text_overlap_ratio(anchor_before, str(out.get("core") or "")),
    )
    if overlap > 0.3 and anchor_before:
        return before, stats, tr
    return out, stats, tr


async def revise_weak_blocks(
    dehydrator,
    *,
    blocks: dict[str, Any],
    corpus_stats: dict[str, Any],
    traits: dict[str, Any],
    dimensions: dict[str, float],
    samples: list[dict],
    judge_blocks: dict[str, Any] | None = None,
    threshold: float = 60.0,
    history_gaps: dict[str, float] | None = None,
    config: dict | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Backward-compat wrapper: blocks path via modules revise."""
    mods = legacy_blocks_to_modules(blocks, corpus_stats=corpus_stats)
    llm_scores = {
        "language_fidelity": float(dimensions.get("tone", dimensions.get("language_fidelity", 50))),
        "posture_stability": float(dimensions.get("persona", dimensions.get("posture_stability", 50))),
        "boundary_integrity": float(dimensions.get("persona", 50)),
        "persona_coherence": float(dimensions.get("persona", 50)),
        "scene_resilience": float(dimensions.get("persona", 50)),
        "catchphrase_accuracy": float(dimensions.get("meme", dimensions.get("catchphrase", 50))),
    }
    cfg = config if isinstance(config, dict) else {}
    new_mods, stats, tr = await revise_modules(
        dehydrator,
        cfg,
        modules=mods,
        corpus_stats=corpus_stats,
        traits=traits,
        llm_scores=llm_scores,
        samples=samples,
        judge_result=judge_blocks,
        threshold=threshold,
        history_gaps=history_gaps,
    )
    return modules_to_legacy_blocks(new_mods), stats, tr


async def _revise_draft(
    dehydrator,
    *,
    draft_anchor: str,
    constraints: dict,
    traits: dict,
    dimensions: dict,
    samples: list[dict],
    suggestion: str,
    history_gaps: dict[str, float] | None = None,
) -> tuple[str, dict, dict]:
    payload = {
        "draft_tone_anchor": draft_anchor,
        "constraints": constraints,
        "traits": traits,
        "dimensions": dimensions,
        "suggestion": suggestion,
        "samples": samples[:2],
    }
    if history_gaps:
        payload["history_gaps"] = history_gaps
    raw = await _llm_chat(
        dehydrator,
        system=REVISE_PROMPT,
        user=json.dumps(payload, ensure_ascii=False),
        temperature=0.3,
        max_tokens=700,
    )
    parsed = _parse_style_json(raw) if raw else None
    if not parsed:
        # Soft local tweak: append brief hint from suggestion
        tweak = draft_anchor
        if suggestion and suggestion not in tweak:
            tweak = (draft_anchor.rstrip("。") + "；" + suggestion[:40] + "。")[:500]
        return tweak, constraints, traits
    new_anchor = parsed["tone_anchor"]
    new_traits = parsed.get("traits") if isinstance(parsed.get("traits"), dict) else traits
    # constraints may ride on parsed if we extend parser; else try raw JSON
    new_c = constraints
    try:
        data = json.loads(raw) if raw.strip().startswith("{") else None
        if data is None:
            m = re.search(r"\{[\s\S]*\}", raw or "")
            data = json.loads(m.group(0)) if m else None
        if isinstance(data, dict) and isinstance(data.get("constraints"), dict):
            new_c = _merge_constraints(constraints, data["constraints"])
    except (json.JSONDecodeError, ValueError, TypeError):
        pass
    return new_anchor, new_c, new_traits if isinstance(new_traits, dict) else traits


def _compute_total_score(dim_out: dict[str, float], weights: dict) -> float:
    w_tone = float(weights.get("tone", 1.5))
    w_len = float(weights.get("sentence_length", 1.0))
    w_punct = float(weights.get("punctuation", 1.0))
    obj_part = (
        w_len * dim_out.get("sentence_length", 50)
        + w_punct * dim_out.get("punctuation", 50)
    ) / max(w_len + w_punct, 1e-6)
    llm_part = (
        dim_out.get("tone", 50)
        + dim_out.get("persona", 50)
        + dim_out.get("meme", 50)
    ) / 3.0
    return (obj_part + w_tone * llm_part) / (1.0 + w_tone)


async def _analyze_draft_variant(
    config: dict,
    *,
    rounds: list[dict] | None = None,
    text: str = "",
    dehydrator=None,
    temperature: float = 0.2,
    extra_system: str = "",
    train_assistants: list[str] | None = None,
) -> dict[str, Any] | None:
    if rounds:
        sample, sample_size = build_sample_from_rounds(rounds)
    else:
        sample, sample_size = build_sample_from_text(text)
    if not sample.strip():
        return None
    corpus_stats = derive_constraints_from_texts(train_assistants) if train_assistants else {}
    system = STYLE_ANALYSIS_PROMPT_V3
    if extra_system:
        system = system + "\n\n" + extra_system
    if corpus_stats:
        system += "\n\n\u8bed\u6599\u7edf\u8ba1\uff1a\n" + stats_summary_for_analysis(corpus_stats)
    raw = await _llm_chat(
        dehydrator,
        system=system,
        user=sample,
        temperature=temperature,
        max_tokens=900,
    )
    modules = parse_analysis_modules(raw, corpus_stats=corpus_stats) if raw else None
    if not modules:
        parsed = _parse_style_json(raw) if raw else None
        if not parsed:
            return None
        constraints = parsed.get("constraints") if isinstance(parsed.get("constraints"), dict) else {}
        if not constraints and train_assistants:
            constraints = derive_constraints_from_texts(train_assistants)
        modules = assemble_modules_from_analysis(parsed, corpus_stats=constraints or corpus_stats)
        corpus_stats = constraints or corpus_stats
    elif not corpus_stats and train_assistants:
        corpus_stats = derive_constraints_from_texts(train_assistants)
        modules = apply_surface_from_stats(modules, corpus_stats, surface_locks_cfg(config))
    if not modules:
        return None
    traits = {}
    profile = build_style_profile(
        tone_anchor=modules_to_tone_anchor(modules),
        traits=traits,
        sample_size=sample_size,
        constraints=corpus_stats or None,
    )
    profile["modules"] = normalize_modules(modules)
    profile["blocks"] = modules_to_legacy_blocks(modules)
    profile["corpus_stats"] = corpus_stats
    return profile


async def _evaluate_dialogue_holdout(
    dehydrator,
    *,
    holdout: list[dict],
    modules: dict[str, Any] | None = None,
    blocks: dict | None = None,
    tone_anchor: str = "",
    constraints: dict | None = None,
    exemplars: list[str] | None,
    weights: dict,
    config: dict | None = None,
) -> dict[str, Any] | None:
    """Score one modules set on dialogue holdout (v4 six-dim judge + surface_obj)."""
    cfg = config if isinstance(config, dict) else {}
    if modules is None:
        if blocks is not None:
            modules = legacy_blocks_to_modules(blocks, corpus_stats=constraints)
        else:
            modules = legacy_blocks_to_modules(
                legacy_to_blocks(tone_anchor=tone_anchor, constraints=constraints),
                corpus_stats=constraints,
            )
    samples: list[dict] = []
    obj_dims_acc: dict[str, list[float]] = {}
    judge_maps: list[dict[str, Any]] = []
    skipped = 0
    holdout_refs = [str(h.get("assistant") or "").strip() for h in holdout if str(h.get("assistant") or "").strip()]
    corpus_stats = constraints if isinstance(constraints, dict) else {}

    for h in holdout:
        user_q = str(h.get("user") or "").strip()
        reference = str(h.get("assistant") or "").strip()
        if not user_q or not reference:
            skipped += 1
            continue
        trial = await _trial_reply(
            dehydrator,
            user_q=user_q,
            modules=modules,
            exemplars=exemplars,
        )
        if not trial:
            skipped += 1
            continue
        per_obj, _ = score_objective(trial, reference, corpus_stats, weights)
        obj_score, obj_dims = score_objective_corpus(trial, holdout_refs, corpus_stats, weights)
        for k, v in obj_dims.items():
            obj_dims_acc.setdefault(k, []).append(v)
        judge = await _judge_pair(dehydrator, user_q=user_q, reference=reference, trial=trial)
        if judge.get("scores"):
            judge_maps.append(judge)
        samples.append({
            "user": user_q,
            "reference": reference,
            "trial": trial,
            "objective": round(per_obj, 2),
            "objective_aggregate": round(obj_score, 2),
        })

    if not samples:
        return None

    def _avg(vals: list[float]) -> float:
        return sum(vals) / len(vals) if vals else 50.0

    obj_avg = {k: round(_avg(v), 2) for k, v in obj_dims_acc.items()}
    llm_scores = average_llm_score_maps(judge_maps)
    surface_obj = aggregate_surface_objective(obj_avg, weights)
    fatal, critical, penalty = boundary_thresholds(cfg)
    total = compute_total_score_v2(
        surface_obj=surface_obj,
        llm_scores=llm_scores,
        weights_v2=weights_v2_cfg(cfg),
        boundary_fatal_threshold=fatal,
        boundary_critical_threshold=critical,
        boundary_fatal_penalty=penalty,
    )
    module_suggestions = merge_module_suggestions(judge_maps)
    weak_modules = []
    for jm in judge_maps:
        weak_modules.extend(jm.get("weak_modules") or [])
    weak_modules = list(dict.fromkeys(weak_modules)) or weak_modules_from_scores(
        llm_scores, threshold=revise_threshold(cfg)
    )
    dim_out = {**obj_avg, **llm_scores, "surface_obj": surface_obj}
    diagnostic = build_diagnostic(
        llm_scores=llm_scores,
        surface_obj=surface_obj,
        obj_dimensions=obj_avg,
        weak_modules=weak_modules,
        suggestions=module_suggestions,
    )
    return {
        "score": round(float(total), 2),
        "dimensions": dim_out,
        "samples": samples,
        "skipped_holdout": skipped,
        "suggestion": next(iter(module_suggestions.values()), "\u4fdd\u6301\u8bed\u8a00\u4e0e\u59ff\u6001\u4e00\u81f4\u3002"),
        "llm_scores": llm_scores,
        "surface_obj": surface_obj,
        "module_suggestions": module_suggestions,
        "weak_modules": weak_modules,
        "diagnostic": diagnostic,
        "judge_result": judge_maps[-1] if judge_maps else {},
    }


async def _generate_exploration_candidates(
    config: dict,
    *,
    train: list[dict],
    dehydrator,
    existing: dict,
    explore_k: int,
    resolved_strategy: str,
    history: list[dict],
) -> list[dict[str, Any]]:
    """Return draft candidates for parallel holdout scoring (#35)."""
    train_assistants = [r["assistant"] for r in train]
    candidates: list[dict[str, Any]] = []

    if resolved_strategy == "continue" and history:
        best_row = max(
            (x for x in history if isinstance(x, dict) and x.get("score") is not None),
            key=lambda x: float(x.get("score") or 0),
            default=None,
        )
        if best_row and str(best_row.get("tone_anchor") or "").strip():
            if isinstance(best_row.get("pending_modules"), dict):
                mods = normalize_modules(best_row["pending_modules"])
            elif isinstance(best_row.get("pending_blocks"), dict):
                mods = legacy_blocks_to_modules(best_row["pending_blocks"])
            else:
                mods, _, _ = _candidate_from_draft(best_row)
            cons = existing.get("constraints") if isinstance(existing.get("constraints"), dict) else {}
            traits = existing.get("traits") if isinstance(existing.get("traits"), dict) else {}
            candidates.append(_draft_payload_from_modules(
                mods, cons, traits, label="D-history", from_history=True,
            ))

    if explore_k <= 1 and candidates:
        return candidates[:1]

    variants = [
        ("A-baseline", 0.2, ""),
        ("B-divergent", 0.7, "\u8bf7\u7528\u4e0d\u540c\u7684\u6982\u62ec\u89d2\u5ea6\u63d0\u70bc\u8bed\u6c14\u951a\u70b9\uff0c\u907f\u514d\u4e0e\u5e38\u89c4\u5206\u6790\u91cd\u590d\u3002"),
        ("C-lexical", 0.2, "\u4f18\u5148\u5f52\u7eb3\u53e3\u5934\u7985\u3001\u7528\u8bcd\u3001\u53e5\u5f0f\u8282\u594f\uff0c\u6027\u683c\u63cf\u8ff0\u7b80\u5316\u3002"),
    ]
    for label, temp, extra in variants[: max(0, explore_k)]:
        draft = await _analyze_draft_variant(
            config,
            rounds=train,
            dehydrator=dehydrator,
            temperature=temp,
            extra_system=extra,
            train_assistants=train_assistants,
        )
        if not draft:
            continue
        constraints = draft.get("corpus_stats") if isinstance(draft.get("corpus_stats"), dict) else {}
        if not constraints and isinstance(draft.get("constraints"), dict):
            constraints = draft["constraints"]
        if not constraints:
            constraints = derive_constraints_from_texts(train_assistants)
        mods = draft.get("modules") if isinstance(draft.get("modules"), dict) else legacy_blocks_to_modules(
            draft.get("blocks") if isinstance(draft.get("blocks"), dict) else legacy_to_blocks(
                tone_anchor=str(draft.get("tone_anchor") or ""),
                constraints=constraints,
                traits=draft.get("traits") if isinstance(draft.get("traits"), dict) else {},
            ),
            corpus_stats=constraints,
        )
        candidates.append(_draft_payload_from_modules(
            mods,
            constraints,
            draft.get("traits") if isinstance(draft.get("traits"), dict) else {},
            label=label,
        ))

    if not candidates:
        draft = await analyze_conversation_style(config, rounds=train, dehydrator=dehydrator)
        if draft:
            constraints = draft.get("constraints") if isinstance(draft.get("constraints"), dict) else {}
            if not constraints:
                constraints = derive_constraints_from_texts(train_assistants)
            mods = legacy_blocks_to_modules(
                legacy_to_blocks(
                    tone_anchor=str(draft.get("tone_anchor") or ""),
                    constraints=constraints,
                    traits=draft.get("traits") if isinstance(draft.get("traits"), dict) else {},
                ),
                corpus_stats=constraints,
            )
            candidates.append(_draft_payload_from_modules(
                mods,
                constraints,
                draft.get("traits") if isinstance(draft.get("traits"), dict) else {},
                label="A-baseline",
            ))

    eff = str(existing.get("tone_anchor") or "").strip()
    pending = existing.get("calibration") if isinstance(existing.get("calibration"), dict) else None
    pending_anchor = str((pending or {}).get("pending_tone_anchor") or "").strip()
    if eff and not any(c.get("label") == "D-effective" for c in candidates):
        cons = existing.get("constraints") if isinstance(existing.get("constraints"), dict) else {}
        traits = existing.get("traits") if isinstance(existing.get("traits"), dict) else {}
        mods = legacy_blocks_to_modules(
            legacy_to_blocks(tone_anchor=eff, constraints=cons, traits=traits),
            corpus_stats=cons,
        )
        candidates.append(_draft_payload_from_modules(mods, cons, traits, label="D-effective", from_history=True))
    elif pending_anchor and resolved_strategy == "continue":
        if not any(c.get("label") == "D-pending" for c in candidates):
            pc = pending.get("pending_constraints") if isinstance(pending.get("pending_constraints"), dict) else {}
            pt = pending.get("pending_traits") if isinstance(pending.get("pending_traits"), dict) else {}
            pm = pending.get("pending_modules") if isinstance(pending.get("pending_modules"), dict) else None
            pb = pending.get("pending_blocks") if isinstance(pending.get("pending_blocks"), dict) else None
            cons = pc or (existing.get("constraints") if isinstance(existing.get("constraints"), dict) else {})
            if pm:
                mods = normalize_modules(pm)
            elif pb:
                mods = legacy_blocks_to_modules(pb, corpus_stats=cons)
            else:
                mods = legacy_blocks_to_modules(
                    legacy_to_blocks(tone_anchor=pending_anchor, constraints=cons, traits=pt),
                    corpus_stats=cons,
                )
            candidates.append(_draft_payload_from_modules(mods, cons, pt, label="D-pending", from_history=True))

    return candidates


async def _run_revision_loop(
    dehydrator,
    config: dict,
    *,
    modules: dict[str, Any],
    corpus_stats: dict[str, Any],
    traits: dict[str, Any],
    holdout: list[dict],
    exemplars: list[str],
    weights: dict,
    max_rounds: int,
    history_gaps: dict[str, float] | None = None,
    revise_thresh: float = 60.0,
) -> dict[str, Any]:
    best: dict[str, Any] | None = None
    rounds_used = 0
    current_modules = normalize_modules(modules)
    cons = dict(corpus_stats or {})
    tr = dict(traits or {})

    for i in range(max_rounds):
        eval_out = await _evaluate_dialogue_holdout(
            dehydrator,
            holdout=holdout,
            modules=current_modules,
            constraints=cons,
            exemplars=exemplars,
            weights=weights,
            config=config,
        )
        if not eval_out:
            if i < max_rounds - 1:
                current_modules, cons, tr = await revise_modules(
                    dehydrator,
                    config,
                    modules=current_modules,
                    corpus_stats=cons,
                    traits=tr,
                    llm_scores={
                        "language_fidelity": 40,
                        "posture_stability": 40,
                        "boundary_integrity": 40,
                        "persona_coherence": 40,
                        "scene_resilience": 40,
                        "catchphrase_accuracy": 40,
                    },
                    samples=[],
                    judge_result={},
                    threshold=revise_thresh,
                    history_gaps=history_gaps,
                )
            continue

        rounds_used += 1
        candidate = {
            "score": eval_out["score"],
            "dimensions": eval_out["dimensions"],
            "samples": eval_out["samples"],
            "modules": current_modules,
            "blocks": modules_to_legacy_blocks(current_modules),
            "corpus_stats": cons,
            "tone_anchor": modules_to_tone_anchor(current_modules),
            "constraints": cons,
            "traits": tr,
            "skipped_holdout": eval_out.get("skipped_holdout", 0),
            "module_suggestions": eval_out.get("module_suggestions") or {},
            "weak_modules": eval_out.get("weak_modules") or [],
            "diagnostic": eval_out.get("diagnostic") or {},
            "surface_obj": eval_out.get("surface_obj"),
            "llm_scores": eval_out.get("llm_scores") or {},
        }
        if best is None or candidate["score"] >= best["score"]:
            best = candidate

        if i < max_rounds - 1:
            current_modules, cons, tr = await revise_modules(
                dehydrator,
                config,
                modules=current_modules,
                corpus_stats=cons,
                traits=tr,
                llm_scores=eval_out.get("llm_scores") if isinstance(eval_out.get("llm_scores"), dict) else {},
                samples=eval_out["samples"],
                judge_result=eval_out.get("judge_result") if isinstance(eval_out.get("judge_result"), dict) else {},
                threshold=revise_thresh,
                history_gaps=history_gaps,
            )

    if best is None:
        return {"ok": False, "skip_reason": "\u7559\u51fa\u8bd5\u5199\u5168\u90e8\u4e3a\u7a7a\uff0c\u65e0\u6cd5\u6253\u5206"}
    return {"ok": True, "best": best, "rounds_used": rounds_used}


def _best_modules(best: dict[str, Any]) -> dict[str, Any]:
    if isinstance(best.get("modules"), dict):
        return normalize_modules(best["modules"])
    if isinstance(best.get("blocks"), dict):
        return legacy_blocks_to_modules(best["blocks"])
    return empty_modules()


def _calibration_report_from_best(best: dict[str, Any], *, below: bool, min_score: float) -> dict[str, Any]:
    mods = _best_modules(best)
    return {
        "pending_modules": mods,
        "pending_blocks": modules_to_legacy_blocks(mods),
        "pending_tone_anchor": modules_to_tone_anchor(mods),
        "pending_constraints": best.get("constraints") if isinstance(best.get("constraints"), dict) else best.get("corpus_stats"),
        "pending_traits": best.get("traits") if isinstance(best.get("traits"), dict) else {},
        "module_suggestions": best.get("module_suggestions") if isinstance(best.get("module_suggestions"), dict) else {},
        "weak_modules": best.get("weak_modules") if isinstance(best.get("weak_modules"), list) else [],
        "diagnostic": best.get("diagnostic") if isinstance(best.get("diagnostic"), dict) else {},
        "surface_obj": best.get("surface_obj"),
        "below_min_score": below,
        "min_score_to_apply": min_score,
    }


def rounds_from_chain_nodes(nodes: list[dict] | None) -> list[dict]:
    """Pair consecutive user/assistant nodes into rounds."""
    rounds: list[dict] = []
    pending_user: str | None = None
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        role = str(n.get("role") or "").strip().lower()
        content = str(n.get("content") or "").strip()
        if not content:
            continue
        if role in ("user", "human", "我", "用户"):
            pending_user = content
        elif role in ("assistant", "ai", "助手") and pending_user:
            rounds.append({"user": pending_user, "assistant": content})
            pending_user = None
    return rounds


def load_rounds_for_group(
    config: dict,
    group_id: str,
    *,
    text: str = "",
    mode: str = "auto",
    persona_speaker: str | None = None,
) -> list[dict]:
    """Resolve rounds from pasted text or the group's first chain."""
    text = (text or "").strip()
    if text:
        from persona_sample_parser import parse_sample

        parsed = parse_sample(text, persona_speaker=persona_speaker, mode=mode)
        if parsed.get("mode") == "dialogue":
            return parsed.get("rounds") or []
        return []

    store = MemoryGroupStore(config)
    group = store.get(group_id)
    if not group:
        return []
    chain_ids = [str(x).strip() for x in (group.get("chain_ids") or []) if str(x).strip()]
    if not chain_ids:
        return []
    from chain_store import ChainStore

    chain = ChainStore(config).get(chain_ids[0])
    if not chain:
        return []
    return rounds_from_chain_nodes(chain.get("nodes") or [])


async def _run_corpus_calibration(
    config: dict,
    gid: str,
    *,
    segments: list[str],
    speakers: list[dict] | None,
    dehydrator,
    group_store: MemoryGroupStore,
    cfg: dict,
    strategy: str | None = None,
    sample_text: str = "",
) -> dict[str, Any]:
    corpus_cfg = cfg.get("corpus") if isinstance(cfg.get("corpus"), dict) else {}
    min_segments = int(corpus_cfg.get("min_segments", 6) or 6)
    min_chars = int(corpus_cfg.get("min_chars", 200) or 200)
    probe_count = max(1, int(corpus_cfg.get("probe_count", 3) or 3))
    holdout_n = int(cfg.get("holdout_rounds", 3) or 3)
    max_rounds = max(1, int(cfg.get("max_rounds", 2) or 2))
    weights = cfg.get("weights") if isinstance(cfg.get("weights"), dict) else {}

    train, holdout, skip = split_corpus_train_holdout(
        segments,
        min_segments=min_segments,
        min_chars=min_chars,
    )
    if skip:
        return {"ok": False, "skip_reason": skip, "status_code": 422}

    store = group_store
    group = store.get(gid)
    existing = get_group_style_profile(config, gid) or {}
    history = existing.get("calibration_history") if isinstance(existing.get("calibration_history"), list) else []
    resolved_strategy = _resolve_strategy(strategy, has_history=bool(history))
    sample_hash = compute_sample_hash(text=sample_text)
    exemplar_n = exemplars_in_trial_count(config)

    train_text = "\n\n".join(train)
    draft = await analyze_conversation_style(
        config,
        text=train_text,
        dehydrator=dehydrator,
    )
    if not draft:
        anchor = str(existing.get("tone_anchor") or "").strip()
        if not anchor:
            return {"ok": False, "skip_reason": "无法生成草稿锚点", "status_code": 422}
        constraints = existing.get("constraints") if isinstance(existing.get("constraints"), dict) else {}
        if not constraints:
            constraints = derive_constraints_from_texts(train)
        traits = existing.get("traits") if isinstance(existing.get("traits"), dict) else {}
        draft = build_style_profile(tone_anchor=anchor, traits=traits, sample_size=len(train), constraints=constraints)
    else:
        constraints = draft.get("constraints") if isinstance(draft.get("constraints"), dict) else {}
        if not constraints:
            constraints = derive_constraints_from_texts(train)
            draft["constraints"] = constraints

    tone_anchor = str(draft.get("tone_anchor") or "").strip()
    traits = draft.get("traits") if isinstance(draft.get("traits"), dict) else {}
    constraints = draft.get("constraints") if isinstance(draft.get("constraints"), dict) else constraints
    modules = legacy_blocks_to_modules(
        legacy_to_blocks(tone_anchor=tone_anchor, constraints=constraints, traits=traits),
        corpus_stats=constraints,
    )
    exemplars = select_style_exemplars(train, count=exemplar_n)
    probes = await _resolve_probe_prompts(dehydrator, config, train_text=train_text, count=probe_count)

    best: dict[str, Any] | None = None
    rounds_used = 0
    min_score = min_score_to_apply(cfg)
    current_modules = normalize_modules(modules)
    cons = dict(constraints)
    tr = dict(traits)
    revise_thresh = revise_threshold(config)
    fatal, critical, penalty = boundary_thresholds(config)

    for i in range(max_rounds):
        samples: list[dict] = []
        obj_dims_acc: dict[str, list[float]] = {}
        judge_maps: list[dict[str, Any]] = []
        skipped_holdout = 0

        for probe in probes:
            trial = await _trial_reply(
                dehydrator,
                user_q=probe,
                modules=current_modules,
                exemplars=exemplars,
            )
            if not trial:
                skipped_holdout += 1
                continue
            obj_score, obj_dims = score_objective_corpus(trial, holdout, cons, weights)
            for k, v in obj_dims.items():
                obj_dims_acc.setdefault(k, []).append(v)
            judge = await _judge_corpus(dehydrator, excerpts=holdout, trial=trial)
            if judge.get("scores"):
                judge_maps.append(judge)
            ref_excerpt = "\n".join(holdout[:2])
            samples.append({
                "probe": probe,
                "reference_excerpt": ref_excerpt,
                "trial": trial,
                "objective": round(obj_score, 2),
            })

        if not samples:
            if i < max_rounds - 1:
                current_modules, cons, tr = await revise_modules(
                    dehydrator,
                    config,
                    modules=current_modules,
                    corpus_stats=cons,
                    traits=tr,
                    llm_scores={
                        "language_fidelity": 40,
                        "posture_stability": 40,
                        "boundary_integrity": 40,
                        "persona_coherence": 40,
                        "scene_resilience": 40,
                        "catchphrase_accuracy": 40,
                    },
                    samples=[],
                    judge_result={},
                    threshold=revise_thresh,
                )
            continue

        rounds_used += 1

        def _avg(vals: list[float]) -> float:
            return sum(vals) / len(vals) if vals else 50.0

        obj_avg = {k: round(_avg(v), 2) for k, v in obj_dims_acc.items()}
        llm_scores = average_llm_score_maps(judge_maps)
        surface_obj = aggregate_surface_objective(obj_avg, weights)
        total = compute_total_score_v2(
            surface_obj=surface_obj,
            llm_scores=llm_scores,
            weights_v2=weights_v2_cfg(config),
            boundary_fatal_threshold=fatal,
            boundary_critical_threshold=critical,
            boundary_fatal_penalty=penalty,
        )
        module_suggestions = merge_module_suggestions(judge_maps)
        weak_mods = list(dict.fromkeys(sum([j.get("weak_modules") or [] for j in judge_maps], [])))
        dim_out = {**obj_avg, **llm_scores, "surface_obj": surface_obj}
        diagnostic = build_diagnostic(
            llm_scores=llm_scores,
            surface_obj=surface_obj,
            obj_dimensions=obj_avg,
            weak_modules=weak_mods,
            suggestions=module_suggestions,
        )

        candidate = {
            "score": round(float(total), 2),
            "dimensions": dim_out,
            "samples": samples,
            "modules": current_modules,
            "blocks": modules_to_legacy_blocks(current_modules),
            "corpus_stats": cons,
            "tone_anchor": modules_to_tone_anchor(current_modules),
            "constraints": cons,
            "traits": tr,
            "skipped_holdout": skipped_holdout,
            "module_suggestions": module_suggestions,
            "weak_modules": weak_mods,
            "diagnostic": diagnostic,
            "surface_obj": surface_obj,
            "llm_scores": llm_scores,
        }
        if best is None or candidate["score"] >= best["score"]:
            best = candidate

        if i < max_rounds - 1:
            current_modules, cons, tr = await revise_modules(
                dehydrator,
                config,
                modules=current_modules,
                corpus_stats=cons,
                traits=tr,
                llm_scores=llm_scores,
                samples=samples,
                judge_result=judge_maps[-1] if judge_maps else {},
                threshold=revise_thresh,
            )

    if best is None:
        return {
            "ok": False,
            "skip_reason": "留出试写全部为空，无法打分",
            "status_code": 422,
        }

    effective_anchor = str(existing.get("tone_anchor") or "").strip()
    score_val = float(best["score"])
    below = score_val < min_score

    hist_best = best_history_score(history)
    converged = bool(
        resolved_strategy == "continue"
        and hist_best is not None
        and score_val <= hist_best + 2
    )
    convergence_hint = ""
    if converged:
        convergence_hint = "分数已收敛（较历史最优涨幅 ≤2），建议补充更多样本或换例句后再试。"

    report = _calibration_report_from_best(best, below=below, min_score=min_score)
    hist_entry = {
        "ts": now_iso(),
        "score": best["score"],
        "dimensions": best.get("dimensions") or {},
        "tone_anchor": best.get("tone_anchor") or "",
        "pending_modules": report["pending_modules"],
        "pending_blocks": report["pending_blocks"],
        "sample_mode": "corpus",
        "sample_hash": sample_hash,
        "strategy": resolved_strategy,
    }
    new_history = append_calibration_history(history, hist_entry, limit=history_limit(config))

    calibration = {
        "score": best["score"],
        "dimensions": best["dimensions"],
        "rounds_used": rounds_used,
        "holdout_size": len(holdout),
        "skipped_holdout": int(best.get("skipped_holdout") or 0),
        "samples": best["samples"][:3],
        "calibrated_at": now_iso(),
        "status": "pending_confirm",
        **report,
        "sample_mode": "corpus",
        "segments_used": len(train) + len(holdout),
        "speakers": speakers or [],
        "exemplars": exemplars,
        "sample_hash": sample_hash,
        "strategy": resolved_strategy,
        "converged": converged,
        "convergence_hint": convergence_hint,
        "history": new_history[-10:],
    }

    profile = build_style_profile(
        tone_anchor=effective_anchor,
        traits=existing.get("traits") if isinstance(existing.get("traits"), dict) else {},
        sample_size=int(existing.get("sample_size") or len(train) + len(holdout)),
        constraints=existing.get("constraints") if isinstance(existing.get("constraints"), dict) else None,
        calibration=calibration,
    )
    profile["calibration_history"] = new_history
    if isinstance(existing.get("constraints"), dict):
        profile["constraints"] = existing["constraints"]
    if existing.get("manual"):
        profile["manual"] = True
    if existing.get("analyzed_at"):
        profile["analyzed_at"] = existing["analyzed_at"]

    saved = store.set_style_profile(gid, profile)
    sp = (saved or {}).get("style_profile") if saved else profile
    return {
        "ok": True,
        "style_profile": sp,
        "calibration": calibration,
        "status_code": 200,
    }


async def run_calibration(
    config: dict,
    group_id: str,
    *,
    text: str = "",
    rounds: list[dict] | None = None,
    mode: str = "auto",
    persona_speaker: str | None = None,
    strategy: str | None = None,
    dehydrator=None,
    group_store: MemoryGroupStore | None = None,
) -> dict[str, Any]:
    """
    Run calibration loop. Persists pending report without overwriting effective tone_anchor.
    Returns {ok, skip_reason?, style_profile?, calibration?}.
    """
    gid = normalize_group_id(group_id)
    if not gid or is_default_live_group(gid):
        return {"ok": False, "skip_reason": "本地对话组不支持风格校准", "status_code": 422}
    if not calibration_enabled(config):
        return {"ok": False, "skip_reason": "校准已关闭（persona.calibration.enabled=false）", "status_code": 422}

    cfg = calibration_cfg(config)
    holdout_n = int(cfg.get("holdout_rounds", 3) or 3)
    max_rounds = max(1, int(cfg.get("max_rounds", 2) or 2))
    weights = cfg.get("weights") if isinstance(cfg.get("weights"), dict) else {}

    store = group_store or MemoryGroupStore(config)
    group = store.get(gid)
    if not group:
        return {"ok": False, "skip_reason": "memory group not found", "status_code": 404}

    if rounds is None:
        if (text or "").strip():
            from persona_sample_parser import parse_sample

            parsed = parse_sample(text, persona_speaker=persona_speaker, mode=mode)
            if parsed.get("mode") == "corpus":
                if dehydrator is None:
                    from dehydrator import Dehydrator

                    dehydrator = Dehydrator(config)
                if not getattr(dehydrator, "api_available", False) or not getattr(dehydrator, "client", None):
                    return {"ok": False, "skip_reason": "LLM 不可用，无法跑校准", "status_code": 422}
                segments = parsed.get("segments") or []
                if not segments:
                    return {
                        "ok": False,
                        "skip_reason": "语料不足或无法解析为语料模式",
                        "status_code": 422,
                    }
                return await _run_corpus_calibration(
                    config,
                    gid,
                    segments=segments,
                    speakers=parsed.get("speakers"),
                    dehydrator=dehydrator,
                    group_store=store,
                    cfg=cfg,
                    strategy=strategy,
                    sample_text=text,
                )
            rounds = parsed.get("rounds") or []
        else:
            rounds = load_rounds_for_group(config, gid, text=text, mode=mode, persona_speaker=persona_speaker)
    train, holdout, skip = split_train_holdout(rounds, holdout_n=holdout_n)
    if skip:
        return {"ok": False, "skip_reason": skip, "status_code": 422}

    if dehydrator is None:
        from dehydrator import Dehydrator

        dehydrator = Dehydrator(config)
    if not getattr(dehydrator, "api_available", False) or not getattr(dehydrator, "client", None):
        return {"ok": False, "skip_reason": "LLM 不可用，无法跑校准", "status_code": 422}

    if not getattr(dehydrator, "api_available", False) or not getattr(dehydrator, "client", None):
        return {"ok": False, "skip_reason": "LLM 不可用，无法跑校准", "status_code": 422}

    existing = get_group_style_profile(config, gid) or {}
    history = existing.get("calibration_history") if isinstance(existing.get("calibration_history"), list) else []
    resolved_strategy = _resolve_strategy(strategy, has_history=bool(history))
    sample_hash = compute_sample_hash(text=text, rounds=rounds)
    exemplar_n = exemplars_in_trial_count(config)
    explore_k = explore_candidates_count(config)
    train_assistants = [r["assistant"] for r in train]
    exemplars = select_style_exemplars(train_assistants, count=exemplar_n)

    history_gaps: dict[str, float] | None = None
    if resolved_strategy == "continue" and history:
        best_row = max(
            (x for x in history if isinstance(x, dict) and x.get("score") is not None),
            key=lambda x: float(x.get("score") or 0),
            default=None,
        )
        if best_row:
            history_gaps = compute_history_gaps(best_row.get("dimensions") if isinstance(best_row.get("dimensions"), dict) else {})

    drafts = await _generate_exploration_candidates(
        config,
        train=train,
        dehydrator=dehydrator,
        existing=existing,
        explore_k=explore_k,
        resolved_strategy=resolved_strategy,
        history=history,
    )
    if not drafts:
        anchor = str(existing.get("tone_anchor") or "").strip()
        if not anchor:
            return {"ok": False, "skip_reason": "无法生成草稿锚点", "status_code": 422}
        drafts = [_draft_payload_from_modules(
            legacy_blocks_to_modules(
                legacy_to_blocks(
                    tone_anchor=anchor,
                    constraints=existing.get("constraints") if isinstance(existing.get("constraints"), dict) else derive_constraints_from_texts(train_assistants),
                    traits=existing.get("traits") if isinstance(existing.get("traits"), dict) else {},
                ),
                corpus_stats=existing.get("constraints") if isinstance(existing.get("constraints"), dict) else derive_constraints_from_texts(train_assistants),
            ),
            existing.get("constraints") if isinstance(existing.get("constraints"), dict) else derive_constraints_from_texts(train_assistants),
            existing.get("traits") if isinstance(existing.get("traits"), dict) else {},
            label="fallback",
            from_history=True,
        )]

    ranked_candidates: list[dict[str, Any]] = []
    for draft in drafts:
        mods, cons, tr = _candidate_from_draft(draft)
        if not modules_to_tone_anchor(mods):
            continue
        ev = await _evaluate_dialogue_holdout(
            dehydrator,
            holdout=holdout,
            modules=mods,
            constraints=cons,
            exemplars=exemplars,
            weights=weights,
            config=config,
        )
        if not ev:
            continue
        ranked_candidates.append({
            "label": draft.get("label") or "candidate",
            "anchor_preview": render_modules_preview(mods),
            "score": ev["score"],
            "dimensions": ev["dimensions"],
            "modules": mods,
            "blocks": modules_to_legacy_blocks(mods),
            "corpus_stats": cons,
            "tone_anchor": modules_to_tone_anchor(mods),
            "constraints": cons,
            "traits": tr,
            "samples": ev.get("samples") or [],
        })

    if not ranked_candidates:
        return {"ok": False, "skip_reason": "留出试写全部为空，无法打分", "status_code": 422}

    ranked_candidates.sort(key=lambda x: float(x.get("score") or 0), reverse=True)
    winner = ranked_candidates[0]
    win_mods, win_cons, win_traits = _candidate_from_draft(winner)

    rev = await _run_revision_loop(
        dehydrator,
        config,
        modules=win_mods,
        corpus_stats=win_cons,
        traits=win_traits,
        holdout=holdout,
        exemplars=exemplars,
        weights=weights,
        max_rounds=max_rounds,
        history_gaps=history_gaps,
        revise_thresh=revise_threshold(config),
    )
    if not rev.get("ok"):
        return {"ok": False, "skip_reason": rev.get("skip_reason") or "校准失败", "status_code": 422}

    best = rev["best"]
    rounds_used = int(rev.get("rounds_used") or 0)
    min_score = min_score_to_apply(cfg)
    effective_anchor = str(existing.get("tone_anchor") or "").strip()
    score_val = float(best["score"])
    below = score_val < min_score

    hist_best = best_history_score(history)
    converged = bool(
        resolved_strategy == "continue"
        and hist_best is not None
        and score_val <= hist_best + 2
    )
    convergence_hint = ""
    if converged:
        convergence_hint = "分数已收敛（较历史最优涨幅 ≤2），建议补充更多样本或换例句后再试。"

    report = _calibration_report_from_best(best, below=below, min_score=min_score)
    hist_entry = {
        "ts": now_iso(),
        "score": best["score"],
        "dimensions": best.get("dimensions") or {},
        "tone_anchor": best.get("tone_anchor") or "",
        "pending_modules": report["pending_modules"],
        "pending_blocks": report["pending_blocks"],
        "sample_mode": "dialogue",
        "sample_hash": sample_hash,
        "strategy": resolved_strategy,
    }
    new_history = append_calibration_history(history, hist_entry, limit=history_limit(config))

    calibration = {
        "score": best["score"],
        "dimensions": best["dimensions"],
        "rounds_used": rounds_used,
        "holdout_size": len(holdout),
        "skipped_holdout": int(best.get("skipped_holdout") or 0),
        "samples": best["samples"][:3],
        "calibrated_at": now_iso(),
        "status": "pending_confirm",
        **report,
        "sample_mode": "dialogue",
        "speakers": [],
        "exemplars": exemplars,
        "candidates": [
            {
                "label": c.get("label"),
                "anchor_preview": c.get("anchor_preview"),
                "score": c.get("score"),
                "dimensions": c.get("dimensions"),
            }
            for c in ranked_candidates
        ],
        "sample_hash": sample_hash,
        "strategy": resolved_strategy,
        "converged": converged,
        "convergence_hint": convergence_hint,
        "history": new_history[-10:],
    }

    profile = build_style_profile(
        tone_anchor=effective_anchor,
        traits=existing.get("traits") if isinstance(existing.get("traits"), dict) else {},
        sample_size=int(existing.get("sample_size") or len(train) + len(holdout)),
        constraints=existing.get("constraints") if isinstance(existing.get("constraints"), dict) else None,
        calibration=calibration,
    )
    profile["calibration_history"] = new_history
    if isinstance(existing.get("constraints"), dict):
        profile["constraints"] = existing["constraints"]
    if existing.get("manual"):
        profile["manual"] = True
    if existing.get("analyzed_at"):
        profile["analyzed_at"] = existing["analyzed_at"]

    saved = store.set_style_profile(gid, profile)
    sp = (saved or {}).get("style_profile") if saved else profile
    return {
        "ok": True,
        "style_profile": sp,
        "calibration": calibration,
        "status_code": 200,
    }


def apply_pending_calibration(
    config: dict,
    group_id: str,
    *,
    action: str = "apply",
    group_store: MemoryGroupStore | None = None,
) -> dict[str, Any]:
    """Apply or reject pending calibration. apply copies pending_* into effective fields."""
    gid = normalize_group_id(group_id)
    if not gid or is_default_live_group(gid):
        return {"ok": False, "skip_reason": "本地对话组不支持风格校准", "status_code": 422}

    store = group_store or MemoryGroupStore(config)
    group = store.get(gid)
    if not group:
        return {"ok": False, "skip_reason": "memory group not found", "status_code": 404}

    existing = group.get("style_profile") if isinstance(group.get("style_profile"), dict) else None
    if not existing:
        return {"ok": False, "skip_reason": "无风格画像", "status_code": 422}
    cal = existing.get("calibration") if isinstance(existing.get("calibration"), dict) else None
    if not cal or cal.get("status") != "pending_confirm":
        return {"ok": False, "skip_reason": "没有待确认的校准结果", "status_code": 422}

    action = (action or "apply").strip().lower()
    if action == "reject":
        cal = dict(cal)
        cal["status"] = "rejected"
        profile = dict(existing)
        profile["calibration"] = cal
        saved = store.set_style_profile(gid, profile)
        return {"ok": True, "style_profile": (saved or {}).get("style_profile") if saved else profile, "status_code": 200}

    if action != "apply":
        return {"ok": False, "skip_reason": "action 须为 apply 或 reject", "status_code": 422}

    pending_modules = cal.get("pending_modules") if isinstance(cal.get("pending_modules"), dict) else None
    pending_blocks = cal.get("pending_blocks") if isinstance(cal.get("pending_blocks"), dict) else None
    if pending_modules:
        pending_anchor = modules_to_tone_anchor(pending_modules)
    elif pending_blocks:
        pending_anchor = modules_to_tone_anchor(legacy_blocks_to_modules(pending_blocks))
    else:
        pending_anchor = str(cal.get("pending_tone_anchor") or "").strip()
    if not pending_anchor:
        return {"ok": False, "skip_reason": "待采纳锚点为空", "status_code": 422}

    cal = dict(cal)
    cal["status"] = "applied"
    cal["applied_at"] = now_iso()

    profile = dict(existing)
    profile["tone_anchor"] = pending_anchor[:500]
    if pending_modules:
        profile["persona_modules"] = normalize_modules(pending_modules)
    if pending_blocks:
        profile["persona_blocks"] = normalize_blocks(pending_blocks)
    elif pending_modules:
        profile["persona_blocks"] = modules_to_legacy_blocks(pending_modules)
    if isinstance(cal.get("pending_constraints"), dict):
        profile["constraints"] = cal["pending_constraints"]
    if isinstance(cal.get("pending_traits"), dict):
        profile["traits"] = cal["pending_traits"]
    if isinstance(cal.get("exemplars"), list) and cal["exemplars"]:
        profile["exemplars"] = cal["exemplars"]
    if isinstance(existing.get("calibration_history"), list):
        profile["calibration_history"] = existing["calibration_history"]
    profile["calibration"] = cal
    saved = store.set_style_profile(gid, profile)
    return {"ok": True, "style_profile": (saved or {}).get("style_profile") if saved else profile, "status_code": 200}


def maybe_auto_apply_calibration(
    config: dict,
    group_id: str,
    *,
    group_store: MemoryGroupStore | None = None,
) -> dict[str, Any]:
    """Auto path: apply pending only when score >= min_score_to_apply; else leave pending."""
    store = group_store or MemoryGroupStore(config)
    group = store.get(normalize_group_id(group_id) or "")
    if not group:
        return {"ok": False, "applied": False, "skip_reason": "memory group not found"}
    existing = group.get("style_profile") if isinstance(group.get("style_profile"), dict) else None
    if not existing:
        return {"ok": False, "applied": False, "skip_reason": "无风格画像"}
    cal = existing.get("calibration") if isinstance(existing.get("calibration"), dict) else None
    if not cal or cal.get("status") != "pending_confirm":
        return {"ok": False, "applied": False, "skip_reason": "没有待确认的校准结果"}

    min_score = min_score_to_apply(config, from_persona_root=True)
    try:
        score = float(cal.get("score")) if cal.get("score") is not None else None
    except (TypeError, ValueError):
        score = None

    if score is None or score < min_score:
        # Ensure flag is set for UI warning; stay pending
        if not cal.get("below_min_score"):
            cal = dict(cal)
            cal["below_min_score"] = True
            cal["min_score_to_apply"] = min_score
            profile = dict(existing)
            profile["calibration"] = cal
            store.set_style_profile(normalize_group_id(group_id) or group_id, profile)
        return {
            "ok": True,
            "applied": False,
            "below_min_score": True,
            "score": score,
            "min_score_to_apply": min_score,
        }

    applied = apply_pending_calibration(
        config,
        group_id,
        action="apply",
        group_store=store,
    )
    return {
        "ok": bool(applied.get("ok")),
        "applied": bool(applied.get("ok")),
        "below_min_score": False,
        "score": score,
        "min_score_to_apply": min_score,
        "style_profile": applied.get("style_profile"),
    }
