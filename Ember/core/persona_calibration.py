# ============================================================
# Module: Persona style calibration loop (persona_calibration.py)
# Analyze -> trial write -> score -> revise -> pending_confirm -> apply
# ============================================================

from __future__ import annotations

import json
import logging
import math
import re
from typing import Any

from memory_group_store import MemoryGroupStore, is_default_live_group, normalize_group_id
from persona_analyzer import (
    _parse_style_json,
    analyze_conversation_style,
    build_style_profile,
    get_group_style_profile,
)
from utils import now_iso

logger = logging.getLogger("reverie.persona.calibration")

MIN_ROUNDS_FOR_CALIBRATION = 5

TRIAL_SYSTEM_TMPL = """你是一个对话助手。请严格按下列语气锚点回复用户；不要引用记忆或旧剧情。

【语气锚点】
{anchor}
{constraints_block}
只输出回复正文，不要解释规则。"""

JUDGE_PROMPT = """你是风格评审员。对比「参考回复」与「试写回复」，从语气/人格/梗与自嘲三个维度打 0~100 分，并给一句具体修改建议。

输出纯 JSON：
{
  "tone": 0,
  "persona": 0,
  "meme": 0,
  "suggestion": "一句具体修改建议"
}"""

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


def calibration_enabled(config: dict) -> bool:
    return bool(calibration_cfg(config).get("enabled", True))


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


async def _trial_reply(
    dehydrator,
    *,
    user_q: str,
    tone_anchor: str,
    constraints: dict | None,
) -> str:
    cblock = compress_constraints(constraints)
    system = TRIAL_SYSTEM_TMPL.format(
        anchor=tone_anchor.strip(),
        constraints_block=("\n" + cblock) if cblock else "",
    )
    return await _llm_chat(dehydrator, system=system, user=user_q, temperature=0.5, max_tokens=400)


async def _judge_pair(dehydrator, *, user_q: str, reference: str, trial: str) -> dict[str, Any]:
    user = f"用户提问：{user_q}\n\n参考回复：{reference}\n\n试写回复：{trial}"
    raw = await _llm_chat(dehydrator, system=JUDGE_PROMPT, user=user, temperature=0.1, max_tokens=256)
    if not raw:
        return {"tone": 50, "persona": 50, "meme": 50, "suggestion": "无 LLM，仅用客观指标。"}
    return _parse_judge_json(raw)


async def _revise_draft(
    dehydrator,
    *,
    draft_anchor: str,
    constraints: dict,
    traits: dict,
    dimensions: dict,
    samples: list[dict],
    suggestion: str,
) -> tuple[str, dict, dict]:
    payload = {
        "draft_tone_anchor": draft_anchor,
        "constraints": constraints,
        "traits": traits,
        "dimensions": dimensions,
        "suggestion": suggestion,
        "samples": samples[:2],
    }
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


def load_rounds_for_group(config: dict, group_id: str, *, text: str = "") -> list[dict]:
    """Resolve rounds from pasted text or the group's first chain."""
    text = (text or "").strip()
    if text:
        from import_conversation import merge_turns_into_rounds, parse_deepseek_chat

        return merge_turns_into_rounds(parse_deepseek_chat(text))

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


async def run_calibration(
    config: dict,
    group_id: str,
    *,
    text: str = "",
    rounds: list[dict] | None = None,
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
        rounds = load_rounds_for_group(config, gid, text=text)
    train, holdout, skip = split_train_holdout(rounds, holdout_n=holdout_n)
    if skip:
        return {"ok": False, "skip_reason": skip, "status_code": 422}

    if dehydrator is None:
        from dehydrator import Dehydrator

        dehydrator = Dehydrator(config)
    if not getattr(dehydrator, "api_available", False) or not getattr(dehydrator, "client", None):
        return {"ok": False, "skip_reason": "LLM 不可用，无法跑校准", "status_code": 422}

    # Analyze on TRAIN only (holdout invisible)
    draft = await analyze_conversation_style(
        config,
        rounds=train,
        dehydrator=dehydrator,
    )
    existing = get_group_style_profile(config, gid) or {}
    if not draft:
        # Fall back to existing effective anchor + heuristic constraints
        anchor = str(existing.get("tone_anchor") or "").strip()
        if not anchor:
            return {"ok": False, "skip_reason": "无法生成草稿锚点", "status_code": 422}
        constraints = existing.get("constraints") if isinstance(existing.get("constraints"), dict) else {}
        if not constraints:
            constraints = derive_constraints_from_texts([r["assistant"] for r in train])
        traits = existing.get("traits") if isinstance(existing.get("traits"), dict) else {}
        draft = build_style_profile(tone_anchor=anchor, traits=traits, sample_size=len(train), constraints=constraints)
    else:
        constraints = draft.get("constraints") if isinstance(draft.get("constraints"), dict) else {}
        if not constraints:
            constraints = derive_constraints_from_texts([r["assistant"] for r in train])
            draft["constraints"] = constraints

    tone_anchor = str(draft.get("tone_anchor") or "").strip()
    traits = draft.get("traits") if isinstance(draft.get("traits"), dict) else {}
    constraints = draft.get("constraints") if isinstance(draft.get("constraints"), dict) else constraints

    best: dict[str, Any] | None = None
    suggestion = ""
    rounds_used = 0

    for i in range(max_rounds):
        rounds_used = i + 1
        samples: list[dict] = []
        obj_dims_acc: dict[str, list[float]] = {}
        judge_acc = {"tone": [], "persona": [], "meme": []}
        suggestions: list[str] = []

        for h in holdout:
            trial = await _trial_reply(
                dehydrator,
                user_q=h["user"],
                tone_anchor=tone_anchor,
                constraints=constraints,
            )
            if not trial:
                trial = tone_anchor[:80]  # extreme fallback so scoring still runs
            obj_score, obj_dims = score_objective(trial, h["assistant"], constraints, weights)
            for k, v in obj_dims.items():
                obj_dims_acc.setdefault(k, []).append(v)
            judge = await _judge_pair(
                dehydrator,
                user_q=h["user"],
                reference=h["assistant"],
                trial=trial,
            )
            for k in ("tone", "persona", "meme"):
                judge_acc[k].append(float(judge.get(k, 50)))
            if judge.get("suggestion"):
                suggestions.append(str(judge["suggestion"]))
            samples.append({
                "user": h["user"],
                "reference": h["assistant"],
                "trial": trial,
                "objective": round(obj_score, 2),
            })

        def _avg(vals: list[float]) -> float:
            return sum(vals) / len(vals) if vals else 50.0

        dim_out = {k: round(_avg(v), 2) for k, v in obj_dims_acc.items()}
        dim_out["tone"] = round(_avg(judge_acc["tone"]), 2)
        dim_out["persona"] = round(_avg(judge_acc["persona"]), 2)
        dim_out["meme"] = round(_avg(judge_acc["meme"]), 2)

        w_tone = float(weights.get("tone", 1.5))
        w_len = float(weights.get("sentence_length", 1.0))
        w_punct = float(weights.get("punctuation", 1.0))
        obj_part = (
            w_len * dim_out.get("sentence_length", 50)
            + w_punct * dim_out.get("punctuation", 50)
        ) / max(w_len + w_punct, 1e-6)
        llm_part = (dim_out["tone"] + dim_out["persona"] + dim_out["meme"]) / 3.0
        total = (obj_part + w_tone * llm_part) / (1.0 + w_tone)

        candidate = {
            "score": round(float(total), 2),
            "dimensions": dim_out,
            "samples": samples,
            "tone_anchor": tone_anchor,
            "constraints": constraints,
            "traits": traits,
        }
        if best is None or candidate["score"] >= best["score"]:
            best = candidate

        suggestion = suggestions[0] if suggestions else "保持句长与口头禅一致。"
        # Revise for next round (except last)
        if i < max_rounds - 1:
            tone_anchor, constraints, traits = await _revise_draft(
                dehydrator,
                draft_anchor=tone_anchor,
                constraints=constraints,
                traits=traits,
                dimensions=dim_out,
                samples=samples,
                suggestion=suggestion,
            )

    assert best is not None
    # Keep the effective tone_anchor untouched. When the group has none yet the
    # field stays empty rather than adopting the calibrated draft: pending_confirm
    # must never take effect before the user accepts it.
    effective_anchor = str(existing.get("tone_anchor") or "").strip()

    calibration = {
        "score": best["score"],
        "dimensions": best["dimensions"],
        "rounds_used": rounds_used,
        "holdout_size": len(holdout),
        "samples": best["samples"][:3],
        "calibrated_at": now_iso(),
        "status": "pending_confirm",
        "pending_tone_anchor": best["tone_anchor"],
        "pending_constraints": best["constraints"],
        "pending_traits": best["traits"],
    }

    profile = build_style_profile(
        tone_anchor=effective_anchor,
        traits=existing.get("traits") if isinstance(existing.get("traits"), dict) else {},
        sample_size=int(existing.get("sample_size") or len(train) + len(holdout)),
        constraints=existing.get("constraints") if isinstance(existing.get("constraints"), dict) else None,
        calibration=calibration,
    )
    # Preserve existing constraints on effective profile; pending carries new ones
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

    pending_anchor = str(cal.get("pending_tone_anchor") or "").strip()
    if not pending_anchor:
        return {"ok": False, "skip_reason": "待采纳锚点为空", "status_code": 422}

    min_score = float(calibration_cfg(config).get("min_score_to_apply", 0) or 0)
    # Soft gate: still allow apply, but warn via field (UI can show); do not hard-block unless score missing
    score = cal.get("score")
    cal = dict(cal)
    cal["status"] = "applied"
    if score is not None and float(score) < min_score:
        cal["below_min_score"] = True

    profile = dict(existing)
    profile["tone_anchor"] = pending_anchor[:500]
    if isinstance(cal.get("pending_constraints"), dict):
        profile["constraints"] = cal["pending_constraints"]
    if isinstance(cal.get("pending_traits"), dict):
        profile["traits"] = cal["pending_traits"]
    profile["calibration"] = cal
    saved = store.set_style_profile(gid, profile)
    return {"ok": True, "style_profile": (saved or {}).get("style_profile") if saved else profile, "status_code": 200}