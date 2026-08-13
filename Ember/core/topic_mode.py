# ============================================================
# Module: Topic mode (topic_mode.py)
# fresh_page vs memory_thread — control card surfacing vs live tail.
# ============================================================

from __future__ import annotations

import re
from typing import Any, Literal

TopicMode = Literal["fresh_page", "memory_thread", "neutral"]

FRESH_TOPIC_RE = re.compile(
    r"另起一页|翻页|换个话题|聊点别的|聊别的|不想聊这个|不说这个|开新篇|"
    r"重新开始|重新聊|聊点新的|聊点新|换一个新|换个新|新话题|别的话题|"
    r"我们聊点别的|聊什么好呢|你觉得聊什么",
    re.I,
)

EXPLICIT_MEMORY_RE = re.compile(
    r"还记得|不记得|记得吗|记不记得|真的记得|真的不记得|"
    r"之前.*聊|我们.*聊过|回溯|当时|那次",
    re.I,
)


def _surf_cfg(config: dict) -> dict:
    return config.get("surfacing", {}) or {}


def _persona_cfg(config: dict) -> dict:
    return config.get("persona", {}) or {}


def _default_persona_anchor() -> str:
    return (
        "语气：简洁、略犀利，偶单发问号；人机自嘲与技术梗自然穿插；"
        "不客服腔、不堆感叹号；情感克制但有温度。"
        "关系仅来自共同经历，不预设额外人设。"
    )


def get_persona_anchor(config: dict, group_id: str | None = None) -> str:
    if group_id:
        from persona_analyzer import group_tone_anchor

        group_anchor = group_tone_anchor(config, group_id)
        if group_anchor:
            return group_anchor
    raw = (_persona_cfg(config).get("tone_anchor") or "").strip()
    if raw:
        return raw
    return _default_persona_anchor()


def is_fresh_topic_request(query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return False
    return bool(FRESH_TOPIC_RE.search(q))


def is_light_opening(query: str) -> bool:
    """Greeting / short opener — avoid pulling archived cards."""
    from chain_surfacing import is_generic_greeting

    q = (query or "").strip()
    if not q:
        return False
    if is_generic_greeting(q):
        return True
    return bool(re.match(r"^(你好|嗨|哈喽|晚上好|早上好|中午好).{0,4}[!！?？~～\s…]*$", q))


def is_explicit_memory_thread(query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return False
    return bool(EXPLICIT_MEMORY_RE.search(q))


def get_fresh_page_state(conv: dict | None) -> dict | None:
    if not conv:
        return None
    raw = conv.get("fresh_page_state")
    return raw if isinstance(raw, dict) else None


def fresh_page_active(
    conv: dict | None,
    message_count: int,
    config: dict,
) -> bool:
    state = get_fresh_page_state(conv)
    if not state:
        return False
    started = int(state.get("started_message_count") or 0)
    ttl = max(1, int(_surf_cfg(config).get("fresh_page_ttl_turns", 12)))
    return message_count - started <= ttl


def resolve_topic_mode(
    query: str,
    conv: dict | None,
    message_count: int,
    config: dict,
) -> TopicMode:
    """How this turn should treat memory surfacing."""
    if is_fresh_topic_request(query):
        return "fresh_page"
    if is_explicit_memory_thread(query):
        return "memory_thread"
    if fresh_page_active(conv, message_count, config):
        return "fresh_page"
    return "neutral"


def build_fresh_page_state(message_count: int) -> dict[str, Any]:
    return {
        "started_message_count": message_count,
        "reason": "user_request",
    }


def should_skip_card_surfacing(mode: TopicMode, config: dict) -> bool:
    if not bool(_surf_cfg(config).get("fresh_page_skip_cards", True)):
        return False
    return mode == "fresh_page"


def should_skip_session_augment(mode: TopicMode, config: dict) -> bool:
    if not bool(_surf_cfg(config).get("fresh_page_skip_session_augment", True)):
        return False
    return mode in ("fresh_page", "memory_thread")


def format_persona_injection(config: dict, group_id: str | None = None) -> str:
    anchor = get_persona_anchor(config, group_id)
    return (
        "【语气锚点】\n"
        f"{anchor}\n"
        "（仅约束表达方式；勿因语气锚点去编造或引用未出现的旧剧情。）"
    )


def format_fresh_page_injection(config: dict, group_id: str | None = None) -> str:
    return (
        "【新页说明】\n"
        "用户已主动翻页或正在展开新话题。请以本条及最近会话内容为准，"
        "用模型通识自然展开；勿主动扯入过往扮演场景或旧话题情节，"
        "除非用户在本条中明确点名。\n"
        + format_persona_injection(config, group_id)
    )

def resolve_persona_anchor_info(config: dict, group_id: str | None = None) -> dict[str, Any]:
    """Effective persona anchor metadata for session UI (#28c)."""
    gid = str(group_id or "").strip() or None
    profile: dict[str, Any] | None = None
    if gid:
        try:
            from persona_analyzer import get_group_style_profile

            profile = get_group_style_profile(config, gid)
        except Exception:
            profile = None

    anchor = get_persona_anchor(config, gid)
    source = "default"
    adopted_at: str | None = None
    calibration_score: float | None = None
    constraints: dict | None = None

    group_anchor = str((profile or {}).get("tone_anchor") or "").strip()
    if profile and group_anchor:
        cal = profile.get("calibration") if isinstance(profile.get("calibration"), dict) else None
        if cal and cal.get("status") == "applied":
            source = "calibration"
            try:
                calibration_score = float(cal["score"]) if cal.get("score") is not None else None
            except (TypeError, ValueError):
                calibration_score = None
            adopted_at = str(cal.get("applied_at") or cal.get("calibrated_at") or "").strip() or None
        else:
            source = "group"
        raw_c = profile.get("constraints")
        constraints = raw_c if isinstance(raw_c, dict) else None
    elif (_persona_cfg(config).get("tone_anchor") or "").strip():
        source = "default"

    constraints_text = ""
    try:
        from persona_calibration import compress_constraints

        constraints_text = compress_constraints(constraints).strip()
    except Exception:
        constraints_text = ""

    return {
        "anchor": anchor,
        "source": source,
        "group_id": gid,
        "constraints": constraints,
        "constraints_text": constraints_text,
        "adopted_at": adopted_at,
        "calibration_score": calibration_score,
    }

