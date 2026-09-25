# ============================================================
# Module: Persona / style analyzer (persona_analyzer.py)
# Derive per–memory-group conversation style from imported dialogue.
# ============================================================

from __future__ import annotations

import json
import logging
import re
from typing import Any

from memory_group_store import MemoryGroupStore, is_default_live_group
from utils import count_tokens_approx, now_iso

logger = logging.getLogger("reverie.persona")

MAX_SAMPLE_TOKENS = 3200

STYLE_ANALYSIS_PROMPT = """你是一个对话风格分析器。根据用户提供的对话样本，提炼其中助手（AI）的表达方式画像。

分析重点（助手侧）：
1. 语气基调（tone）：简洁/啰嗦、犀利/温和、正式/随意等
2. 句长习惯（sentence_length）
3. 常用词与口头禅（common_words，3~8 个）
4. 标点习惯（punctuation）：问号、省略号、感叹号等倾向
5. 称呼方式（addressing）：对用户的称呼习惯
6. emoji / 表情倾向（emoji_tendency）
7. 梗、自嘲、技术玩笑等（meme_references）

输出纯 JSON（无 markdown），格式：
{
  "tone_anchor": "一句可直接注入系统提示的语气锚点，中文，50~120字，描述助手应如何说话",
  "traits": {
    "tone": "…",
    "sentence_length": "…",
    "common_words": ["词1", "词2"],
    "punctuation": "…",
    "addressing": "…",
    "emoji_tendency": "…",
    "meme_references": "…"
  },
  "constraints": {
    "sentence_length": {"target": 18, "range": [8, 32]},
    "punctuation": {"question": 0.15, "exclamation": 0.02, "ellipsis": 0.08},
    "emoji_rate": 0.0,
    "addressing": "不称呼",
    "common_words": ["词1", "词2"],
    "paragraph_style": "短段，1~3 句"
  }
}

只根据样本归纳，勿编造样本中未出现的具体剧情或人物关系。constraints 可省略。"""


def _persona_cfg(config: dict) -> dict:
    return config.get("persona", {}) or {}


def derive_from_import_enabled(config: dict) -> bool:
    return bool(_persona_cfg(config).get("derive_from_import", True))


def _round_block(rnd: dict) -> str:
    u = str(rnd.get("user") or "").strip()
    a = str(rnd.get("assistant") or "").strip()
    parts: list[str] = []
    if u:
        parts.append(f"[用户] {u}")
    if a:
        parts.append(f"[助手] {a}")
    return "\n".join(parts)


def _trim_to_token_budget(text: str, max_tokens: int) -> str:
    if count_tokens_approx(text) <= max_tokens:
        return text
    # Approximate char budget (~3.5 chars / token for mixed CN/EN)
    budget = max(400, int(max_tokens * 3.5))
    if len(text) <= budget:
        return text
    head = text[: budget // 2]
    tail = text[-(budget // 2) :]
    return head + "\n…\n" + tail


def build_sample_from_rounds(
    rounds: list[dict],
    *,
    max_tokens: int = MAX_SAMPLE_TOKENS,
) -> tuple[str, int]:
    """Pick head + tail + spaced middle rounds; return (sample_text, round_count_in_sample)."""
    usable = [r for r in rounds if _round_block(r).strip()]
    if not usable:
        return "", 0

    n = len(usable)
    if n <= 8:
        picked = usable
    else:
        head = usable[:3]
        tail = usable[-3:]
        middle_pool = usable[3:-3]
        mid_pick: list[dict] = []
        if middle_pool:
            step = max(1, len(middle_pool) // 3)
            for i in range(0, len(middle_pool), step):
                mid_pick.append(middle_pool[i])
                if len(mid_pick) >= 3:
                    break
        picked = head + mid_pick + tail

    blocks = [_round_block(r) for r in picked if _round_block(r).strip()]
    sample = _trim_to_token_budget("\n\n---\n\n".join(blocks), max_tokens)
    return sample, len(picked)


def build_sample_from_text(
    text: str,
    *,
    max_tokens: int = MAX_SAMPLE_TOKENS,
) -> tuple[str, int]:
    """Fallback: use raw import text with head/tail trim."""
    raw = (text or "").strip()
    if not raw:
        return "", 0
    if count_tokens_approx(raw) <= max_tokens:
        return raw, 1
    budget = max(400, int(max_tokens * 3.5))
    if len(raw) <= budget:
        return raw, 1
    head_len = budget * 2 // 3
    tail_len = budget - head_len - 16
    sample = raw[:head_len] + "\n…[省略]…\n" + raw[-tail_len:]
    return _trim_to_token_budget(sample, max_tokens), 1


def _parse_style_json(raw: str) -> dict[str, Any] | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        data = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        # Try to extract first JSON object
        m = re.search(r"\{[\s\S]*\}", cleaned)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except (json.JSONDecodeError, ValueError):
            return None
    if not isinstance(data, dict):
        return None
    tone_anchor = str(data.get("tone_anchor") or "").strip()
    if not tone_anchor:
        return None
    traits_raw = data.get("traits")
    traits: dict[str, Any] = {}
    if isinstance(traits_raw, dict):
        for key in (
            "tone",
            "sentence_length",
            "punctuation",
            "addressing",
            "emoji_tendency",
            "meme_references",
        ):
            val = traits_raw.get(key)
            if val is not None and str(val).strip():
                traits[key] = str(val).strip()
        cw = traits_raw.get("common_words")
        if isinstance(cw, list):
            traits["common_words"] = [
                str(x).strip() for x in cw if str(x).strip()
            ][:12]
        elif isinstance(cw, str) and cw.strip():
            traits["common_words"] = [w.strip() for w in re.split(r"[,，、\s]+", cw) if w.strip()][:12]
    constraints = data.get("constraints") if isinstance(data.get("constraints"), dict) else None
    out: dict[str, Any] = {"tone_anchor": tone_anchor[:500], "traits": traits}
    if constraints:
        out["constraints"] = constraints
    return out


def build_style_profile(
    *,
    tone_anchor: str,
    traits: dict[str, Any] | None = None,
    sample_size: int = 0,
    constraints: dict[str, Any] | None = None,
    calibration: dict[str, Any] | None = None,
) -> dict[str, Any]:
    profile: dict[str, Any] = {
        "tone_anchor": tone_anchor.strip(),
        "traits": traits or {},
        "analyzed_at": now_iso(),
        "sample_size": max(0, int(sample_size)),
    }
    if isinstance(constraints, dict) and constraints:
        profile["constraints"] = constraints
    if isinstance(calibration, dict) and calibration:
        profile["calibration"] = calibration
    return profile


async def analyze_conversation_style(
    config: dict,
    *,
    text: str = "",
    rounds: list[dict] | None = None,
    dehydrator=None,
    max_tokens: int = MAX_SAMPLE_TOKENS,
) -> dict[str, Any] | None:
    """
    Call LLM to derive style_profile dict, or None if skipped/unavailable/failed.
    Silently returns None on any error (import must not fail).
    """
    if not derive_from_import_enabled(config):
        return None

    if rounds:
        sample, sample_size = build_sample_from_rounds(rounds, max_tokens=max_tokens)
    else:
        sample, sample_size = build_sample_from_text(text, max_tokens=max_tokens)
    if not sample.strip():
        return None

    if dehydrator is None:
        from dehydrator import Dehydrator
        dehydrator = Dehydrator(config)

    if not getattr(dehydrator, "api_available", False) or not getattr(dehydrator, "client", None):
        return None

    try:
        response = await dehydrator.client.chat.completions.create(
            model=dehydrator.model,
            messages=[
                {"role": "system", "content": STYLE_ANALYSIS_PROMPT},
                {"role": "user", "content": sample},
            ],
            max_tokens=min(768, int(getattr(dehydrator, "max_tokens", 1024))),
            temperature=0.2,
        )
        if not response.choices:
            return None
        raw = response.choices[0].message.content or ""
        parsed = _parse_style_json(raw)
        if not parsed:
            logger.debug("persona style JSON parse failed: %s", raw[:200])
            return None
        return build_style_profile(
            tone_anchor=parsed["tone_anchor"],
            traits=parsed.get("traits"),
            sample_size=sample_size,
            constraints=parsed.get("constraints") if isinstance(parsed.get("constraints"), dict) else None,
        )
    except Exception as e:
        logger.debug("persona style analysis skipped: %s", e)
        return None


async def attach_style_profile_to_group(
    config: dict,
    group_id: str,
    *,
    text: str = "",
    rounds: list[dict] | None = None,
    dehydrator=None,
    group_store: MemoryGroupStore | None = None,
) -> dict[str, Any] | None:
    """Analyze and persist style_profile on group; skip live/default group."""
    gid = str(group_id or "").strip()
    if not gid or is_default_live_group(gid):
        return None

    store = group_store or MemoryGroupStore(config)
    group = store.get(gid)
    if not group:
        return None

    profile = await analyze_conversation_style(
        config,
        text=text,
        rounds=rounds,
        dehydrator=dehydrator,
    )
    if not profile:
        return None

    saved = store.set_style_profile(gid, profile)
    result = saved.get("style_profile") if saved else profile

    # #18 hook: full calibration only when auto_on_import is enabled (default false).
    # Score >= min_score_to_apply → auto-apply; else leave pending_confirm + below_min_score.
    try:
        from persona_calibration import (
            calibration_cfg,
            calibration_enabled,
            maybe_auto_apply_calibration,
            run_calibration,
        )

        cal_cfg = calibration_cfg(config)
        if (
            calibration_enabled(config)
            and bool(cal_cfg.get("auto_on_import", False))
            and dehydrator is not None
        ):
            await run_calibration(
                config,
                gid,
                text=text,
                rounds=rounds,
                dehydrator=dehydrator,
                group_store=store,
            )
            maybe_auto_apply_calibration(config, gid, group_store=store)
            refreshed = store.get(gid)
            if refreshed and isinstance(refreshed.get("style_profile"), dict):
                result = refreshed["style_profile"]
    except Exception as e:
        logger.debug("auto calibration skipped: %s", e)

    return result


def get_group_style_profile(config: dict, group_id: str | None) -> dict[str, Any] | None:
    """Load style_profile for a group; None for missing/live group."""
    from utils import persona_enabled

    if not persona_enabled(config):
        return None
    gid = str(group_id or "").strip()
    if not gid or is_default_live_group(gid):
        return None
    group = MemoryGroupStore(config).get(gid)
    if not group:
        return None
    raw = group.get("style_profile")
    return raw if isinstance(raw, dict) else None


def group_tone_anchor(config: dict, group_id: str | None) -> str | None:
    profile = get_group_style_profile(config, group_id)
    if not profile:
        return None
    anchor = str(profile.get("tone_anchor") or "").strip()
    return anchor or None
