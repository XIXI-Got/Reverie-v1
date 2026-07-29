# ============================================================
# Module: Narrative surfacing window (narrative_window.py)
# Per-turn before/after node expansion (0..max), AI-selected or heuristic.
# Not a retrieval path — sizes chain narrative windows only.
# Pipeline map: docs/surfacing_pipeline.md
# ============================================================

from __future__ import annotations

import logging
import re
from typing import Any, Literal

from utils import detect_text_language

logger = logging.getLogger("reverie.narrative_window")

NARRATIVE_WINDOW_RULES = (
    "【记忆浮现·上下文窗口】\n"
    "系统在每轮自动浮现记忆前，会判断锚点节点前后各扩展几个节点（0-2）：\n"
    "· 0 = 该方向不扩展（仅锚点附近）\n"
    "· 1 = 扩展 1 个节点（常规承接）\n"
    "· 2 = 扩展 2 个节点（需要更长上下文、追问细节、多线交织）\n"
    "前文扩展对应锚点之前的节点，后文扩展对应锚点之后的节点。"
    "例如锚点在节点4且判为前文1、后文2，则调取节点3-6。\n"
    "你无需在回复中提及窗口数字或节点编号；只需根据已浮现的正文自然接续。"
)

NARRATIVE_WINDOW_RULES_EN = (
    "[Memory surfacing · context window]\n"
    "Before each turn's automatic memory surfacing, the system decides how many nodes "
    "to expand before and after the anchor (0–2 each):\n"
    "· 0 = no expansion on that side (anchor only)\n"
    "· 1 = one node (normal continuation)\n"
    "· 2 = two nodes (needs longer context, follow-up detail, interwoven threads)\n"
    "Before-expansion covers nodes before the anchor; after-expansion covers nodes after.\n"
    "Example: anchor at node 4 with before=1, after=2 → nodes 3–6 are retrieved.\n"
    "Do not mention window numbers or node IDs in your reply; continue naturally from surfaced text."
)

_WINDOW_PARSE_RE = re.compile(
    r"(?:前文|前|before)?\s*([0-2])\s*[,，、]\s*(?:后文|后|after)?\s*([0-2])",
    re.I,
)

_WINDOW_SELECT_SYSTEM = """你是记忆浮现调度器。根据用户当前消息和最近对话，判断锚点记忆向前、向后各扩展几个节点。

刻度（整数 0-2）：
- 0 = 该方向不扩展
- 1 = 扩展 1 个节点（常规承接）
- 2 = 扩展 2 个节点（追问细节、复述、解码、多线交织）

参考：
- 寒暄/短确认 → 偏窄，如 0,1 或 1,0
- 普通话题延续 → 1,1
- 追问细节/「什么意思」/解码 → 2,2
- 「继续」「然后呢」→ 后文可 1-2，前文 0-1

只输出两个整数，英文逗号分隔：前文,后文
不要解释，不要其它文字。"""

_WINDOW_SELECT_SYSTEM_EN = """You are a memory surfacing scheduler. Given the user's current message and recent dialogue, decide how many nodes to expand before and after the anchor memory.

Scale (integers 0–2):
- 0 = no expansion on that side
- 1 = one node (normal continuation)
- 2 = two nodes (detail follow-up, recap, decode, interwoven threads)

Guidelines:
- Small talk / short confirmation → narrow, e.g. 0,1 or 1,0
- Normal topic continuation → 1,1
- Detail / "what do you mean" / decode → 2,2
- "continue" / "and then" → after may be 1–2, before 0–1

Output exactly two integers separated by a comma: before,after
No explanation, no other text."""


def narrative_window_rules(
    text: str | None = None,
    lang: Literal["zh", "en"] | None = None,
) -> str:
    """Return narrative window rules for detected or explicit language."""
    resolved = lang or detect_text_language(text or "")
    return NARRATIVE_WINDOW_RULES_EN if resolved == "en" else NARRATIVE_WINDOW_RULES


def _window_select_system(lang: Literal["zh", "en"]) -> str:
    return _WINDOW_SELECT_SYSTEM_EN if lang == "en" else _WINDOW_SELECT_SYSTEM


def narrative_window_max(config: dict) -> int:
    return max(0, min(int((config.get("chains") or {}).get("narrative_window_max", 2)), 4))


def clamp_window(before: int, after: int, config: dict) -> dict[str, int]:
    cap = narrative_window_max(config)
    return {
        "before": max(0, min(int(before), cap)),
        "after": max(0, min(int(after), cap)),
    }


def default_window(config: dict) -> dict[str, int]:
    chains = config.get("chains") or {}
    return clamp_window(
        int(chains.get("narrative_context_before", 1)),
        int(chains.get("narrative_context_after", 1)),
        config,
    )


def parse_window_response(text: str, config: dict) -> dict[str, int] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    m = _WINDOW_PARSE_RE.search(raw)
    if m:
        return clamp_window(int(m.group(1)), int(m.group(2)), config)
    nums = [int(x) for x in re.findall(r"\b[0-2]\b", raw)]
    if len(nums) >= 2:
        return clamp_window(nums[0], nums[1], config)
    if len(nums) == 1:
        return clamp_window(nums[0], nums[0], config)
    return None


_FOLLOWUP_RE = re.compile(
    r"(?:刚才|刚说|上面|前述|那个|这个|那句|前面|你刚才|你说的|我们刚才|"
    r"\b(?:that|this|it|those|these|earlier|before|above|same)\b)",
    re.I,
)


def is_followup_query(query: str) -> bool:
    """Pronoun / deictic follow-ups that need backward context expansion."""
    return bool(_FOLLOWUP_RE.search(query or ""))


def _with_source(win: dict[str, int], source: str, reason: str) -> dict[str, int]:
    out = dict(win)
    out["source"] = source
    out["reason"] = reason
    return out


def try_heuristic_window(
    query: str,
    conv: dict | None,
    config: dict,
    *,
    query_intent: Any | None = None,
) -> tuple[dict[str, int] | None, str]:
    """
    Heuristic-first window selection. Returns (window, reason) when confident,
    or (None, 'ambiguous') when an LLM micro-call is warranted.
    """
    if query_intent is not None:
        detail = query_intent.detail
        retrospective = query_intent.retrospective
        fresh = query_intent.fresh_topic
        greeting = query_intent.greeting or query_intent.light_opening
        continuation = query_intent.continuation
        followup = query_intent.followup
        topic_mode = query_intent.topic_mode
    else:
        from chain_surfacing import classify_query_intent

        query_intent = classify_query_intent(
            query, config, conv,
            message_count=len((conv or {}).get("messages") or []),
        )
        detail = query_intent.detail
        retrospective = query_intent.retrospective
        fresh = query_intent.fresh_topic
        greeting = query_intent.greeting or query_intent.light_opening
        continuation = query_intent.continuation
        followup = query_intent.followup
        topic_mode = query_intent.topic_mode

    q = (query or "").strip()

    if detail and fresh:
        return None, "ambiguous"
    if followup and fresh:
        return None, "ambiguous"

    if detail:
        return clamp_window(2, 2, config), "detail"
    if retrospective:
        return clamp_window(2, 2, config), "retrospective"
    if fresh or topic_mode == "fresh_page":
        return clamp_window(0, 1, config), "fresh_topic"
    if greeting:
        return clamp_window(0, 1, config), "greeting"
    if continuation:
        return clamp_window(1, 2, config), "continuation"
    if followup:
        return clamp_window(2, 1, config), "followup"
    if len(q) <= 6:
        return clamp_window(0, 1, config), "short"
    if len(q) >= 40:
        return clamp_window(2, 2, config), "long"

    return None, "ambiguous"


def heuristic_window(query: str, conv: dict | None, config: dict) -> dict[str, int]:
    """Fast fallback when LLM selection is off, ambiguous path fails, or heuristics-only."""
    win, reason = try_heuristic_window(query, conv, config)
    if win is not None:
        return win
    return default_window(config)


def window_enabled_for_config(config: dict) -> bool:
    chains = config.get("chains") or {}
    if extraction_sort_is_narrative(config) is False:
        return False
    return bool(chains.get("narrative_window_ai_select", True))


def extraction_sort_is_narrative(config: dict) -> bool:
    mode = str((config.get("chains") or {}).get("extraction_sort", "narrative")).strip().lower()
    return mode == "narrative"


def resolve_window_from_session(config: dict) -> dict[str, int] | None:
    raw = config.get("surfacing_session")
    if not isinstance(raw, dict):
        return None
    win = raw.get("narrative_window")
    if not isinstance(win, dict):
        return None
    if "before" not in win and "after" not in win:
        return None
    return clamp_window(win.get("before", 1), win.get("after", 1), config)


async def select_narrative_window(
    query: str,
    conv: dict | None,
    config: dict,
    *,
    client: Any = None,
    model: str | None = None,
    recent_turns: list[str] | None = None,
    query_intent: Any | None = None,
) -> dict[str, int]:
    """
    Choose per-turn narrative expansion. Heuristic-first when AI select is on;
    LLM micro-call only for ambiguous medium-length turns.
    Returns {"before": 0-2, "after": 0-2, "source": "ai"|"heuristic"|"default", "reason": ...}.
    """
    if not extraction_sort_is_narrative(config):
        return _with_source(default_window(config), "default", "non_narrative")

    chains = config.get("chains") or {}
    if not bool(chains.get("narrative_window_ai_select", True)) or not client:
        win = heuristic_window(query, conv, config)
        return _with_source(win, "heuristic", "ai_select_off")

    heuristic, reason = try_heuristic_window(
        query, conv, config, query_intent=query_intent,
    )
    if heuristic is not None:
        logger.debug(
            "narrative window heuristic %s,%s reason=%s",
            heuristic["before"],
            heuristic["after"],
            reason,
        )
        return _with_source(heuristic, "heuristic", reason)

    logger.debug("narrative window ambiguous reason=%s → llm", reason)
    recent = "\n".join(recent_turns or [])[:800]
    lang = detect_text_language(f"{query}\n{recent}")
    if lang == "en":
        user_block = f"User message: {query}\n"
        if recent:
            user_block += f"Recent dialogue:\n{recent}\n"
        user_block += "Output before,after as two numbers:"
    else:
        user_block = f"用户消息：{query}\n"
        if recent:
            user_block += f"最近对话：\n{recent}\n"
        user_block += "输出前文,后文两个数字："

    try:
        comp = await client.chat.completions.create(
            model=model or "deepseek-chat",
            messages=[
                {"role": "system", "content": _window_select_system(lang)},
                {"role": "user", "content": user_block},
            ],
            max_tokens=16,
            temperature=0.1,
        )
        text = (comp.choices[0].message.content or "").strip()
        parsed = parse_window_response(text, config)
        if parsed:
            logger.debug(
                "narrative window llm %s,%s raw=%r",
                parsed["before"],
                parsed["after"],
                text[:40],
            )
            return _with_source(parsed, "ai", "llm")
        logger.warning("narrative window parse failed raw=%r", text[:80])
    except Exception as e:
        logger.warning(f"narrative window ai select failed: {e}")

    win = heuristic_window(query, conv, config)
    return _with_source(win, "heuristic", "llm_fallback")
