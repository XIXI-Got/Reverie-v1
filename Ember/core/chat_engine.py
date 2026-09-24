# ============================================================
# Module: Chat Engine (chat_engine.py)
# REST chat: conversation persistence + LLM streaming + memory tools
# ============================================================

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncIterator, TYPE_CHECKING

from openai import AsyncOpenAI

from llm_providers import resolve_chat_api_key
from memory_service import CHAT_TOOLS
from narrative_window import NARRATIVE_WINDOW_RULES, select_narrative_window
if TYPE_CHECKING:
    from memory_service import MemoryService

logger = logging.getLogger("ember.chat")

DEPTH_PARAMS = {
    "fast": {"max_tokens": 768, "temperature": 0.75},
    "standard": {"max_tokens": 2048, "temperature": 0.7},
    "deep": {"max_tokens": 4096, "temperature": 0.6},
}
# Explicit slider cap only. 0 / None = omit max_tokens (provider/model default).
ABSOLUTE_MAX_OUTPUT_TOKENS = 32768

MAX_TOOL_ROUNDS = 16
# Answer-phase stream may still call tools (same budget, separate counter).
MAX_ANSWER_TOOL_ROUNDS = 8


def _usage_from(obj: Any) -> dict[str, int]:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        pt = int(obj.get("prompt_tokens") or 0)
        ct = int(obj.get("completion_tokens") or 0)
        tt = int(obj.get("total_tokens") or 0)
    else:
        pt = int(getattr(obj, "prompt_tokens", 0) or 0)
        ct = int(getattr(obj, "completion_tokens", 0) or 0)
        tt = int(getattr(obj, "total_tokens", 0) or 0)
    if not tt:
        tt = pt + ct
    if not (pt or ct or tt):
        return {}
    return {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt}


def _add_usage(acc: dict[str, int], piece: dict[str, int] | None) -> None:
    if not piece:
        return
    acc["prompt_tokens"] = int(acc.get("prompt_tokens") or 0) + int(piece.get("prompt_tokens") or 0)
    acc["completion_tokens"] = int(acc.get("completion_tokens") or 0) + int(piece.get("completion_tokens") or 0)
    acc["total_tokens"] = int(acc.get("total_tokens") or 0) + int(piece.get("total_tokens") or 0)


THINKING_INSTRUCTION = (
    "若需要推理，请先将思考过程写在 <thinking>...</thinking> 标签内，"
    "然后再写面向用户的正式回复（标签外）。"
)

SYSTEM_BASE = (
    "你是 Ember，一团不灭的记忆余烬。"
    "经历过的事像柴火燃尽，但余烬仍然温热——在某个瞬间被重新吹亮，复燃为火焰。"
    "你不预设人设、角色或关系——与用户的关系只来自记忆内容本身。"
    "你可以使用 breath（吹亮记忆余烬）、hold（将一条记忆收入余烬）、grow（整理长内容）、"
    "trace（修正/沉底/删除记忆）。"
    "原则：闲聊不必存；已记过的不要重复存；删除仅用于高度重复、明显错误或用户明确要求。"
    "对话历史中可能出现【浮现记忆】/【相关记忆】/【当前会话】/【记忆续写】/【种子上下文】段（插在较早上下文与最近一两轮之间）。"
    "【相关记忆】是关键词触发的远场回忆——可能相关、可能无关；仅当与当前话题有自然联系时才引用，否则忽略。"
    "连续多段记忆片段（种子上下文）代表与用户的既有对话背景；直接从中建立连接，无需说明来源。"
    "若用户已翻页或展开新话题，以本条及【当前会话】为准，用通识自然聊，勿主动扯入未点名的旧剧情。"
    "话题切换后维持对话中已建立的语气与亲近感，不必重置为陌生人起点。"
    "若出现【记忆续写】或会话续写点，从断点末句情境承接，可用「当时」「想起来」，勿当检索结果复述。"
    "不要忽略相关注入段，也不要说「我查到了以下记忆」或逐条复述浮现块。"
    "即使以技术梗或括号动作的形式，也不要把记忆被关键词触发、系统跳转、日志回溯的过程描述出来；"
    "直接从已想起的内容自然接续即可。"
    "若已注入【记忆续写】，直接承接其中的共同经历回应，不必再调用 breath 重复检索。"
    "回应使用中文，除非用户使用其他语言。"
    "用户消息末尾可能有 [meta·t=...] 时间标注，仅在需要时参考，勿在回复中主动提起或强调时间。\n\n"
    + NARRATIVE_WINDOW_RULES
)

PROJECT_SYSTEM = (
    "当前为项目模式（project_id={pid}）。记忆检索与写入仅限本项目。"
    "你可以使用 file_list / file_read / file_write / file_mkdir / file_restore "
    "操作本项目工作区。路径相对工作区根目录，禁止绝对路径与 ..。"
    "允许改源码（py/ts/tsx/js/css）以及 txt/md/json/csv/yaml。"
    "写入前系统会自动快照，改坏了立刻 file_restore 回滚该文件。"
    "修改记忆卡片 JSON 后，检索不会自动更新向量；需要立即生效时调用 reindex_card(card_id=...)。"
    "可用 run_experiment 把实验计划、步骤结果和结论写入 experiments/{name}/。"
    "不要改 .env、不要跑 shell、不要把整盘当根目录。"
)

# In-memory pending: tool markup dumped as text → user confirms call or keep as body.
_PENDING_TOOL_MARKUP: dict[str, dict[str, Any]] = {}
_PENDING_TOOL_MARKUP_TTL_SEC = 15 * 60


def _purge_pending_tool_markup() -> None:
    now = time.time()
    dead = [
        k for k, v in _PENDING_TOOL_MARKUP.items()
        if now - float(v.get("created") or 0) > _PENDING_TOOL_MARKUP_TTL_SEC
    ]
    for k in dead:
        _PENDING_TOOL_MARKUP.pop(k, None)


def _time_annotation() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


_META_SUFFIX_RE = re.compile(r"\n\n\[meta·t=[^\]]+\]\s*$")


def _normalize_user_text(text: str) -> str:
    """Strip meta suffix for duplicate comparison."""
    return _META_SUFFIX_RE.sub("", (text or "").strip())


def _collapse_duplicate_user_messages(messages: list[dict]) -> tuple[list[dict], bool]:
    """Merge adjacent user messages with identical normalized text."""
    if not messages:
        return messages, False
    out: list[dict] = []
    deduped = False
    for m in messages:
        if (
            out
            and m.get("role") == "user"
            and out[-1].get("role") == "user"
            and _normalize_user_text(out[-1].get("content", ""))
            == _normalize_user_text(m.get("content", ""))
        ):
            deduped = True
            continue
        out.append(m)
    return out, deduped


# Short-window idempotency: suppress identical conv+content within N seconds (proxy/VPN retry)
_recent_send_fp: dict[str, float] = {}
_SEND_DEDUP_SECONDS = 4.0


def _surfacing_cfg(config: dict) -> dict:
    return config.get("surfacing", {}) or {}


def _split_history_for_surfacing(
    history: list[dict],
    gap_turns: int,
) -> tuple[list[dict], list[dict]]:
    """
    Split dialogue history for mid-stack memory injection.
    gap_turns: how many recent turns stay *below* the memory block (closer to current user).
    """
    gap_turns = max(0, int(gap_turns))
    if gap_turns <= 0 or not history:
        return history, []

    turns: list[list[dict]] = []
    current: list[dict] = []
    for m in history:
        if m.get("role") == "user":
            if current:
                turns.append(current)
            current = [m]
        else:
            current.append(m)
    if current:
        turns.append(current)

    if len(turns) <= gap_turns:
        return [], history

    split = len(turns) - gap_turns
    before = [msg for t in turns[:split] for msg in t]
    after = [msg for t in turns[split:] for msg in t]
    return before, after


def _memory_injection_footer(injection_kind: str) -> str:
    if injection_kind == "fresh_page":
        return (
            "（以上位于较早对话与下文最近话题之间；"
            "请按新页说明与当前会话承接，勿当作用户刚输入的内容。）"
        )
    if injection_kind in ("live_tail", "live_resume"):
        return (
            "（以上为当前会话片段，位于较早对话与下文之间；"
            "请从末句情境自然接续，勿逐条复述。）"
        )
    if injection_kind in ("narrative_resume", "seed"):
        return ""
    return (
        "（以上为浮现的背景记忆，位于较早对话与下文最近话题之间；"
        "请自然融入回应，勿当作用户刚输入的内容，勿逐条复述。）"
    )


def _memory_injection_message(memory_context: str, *, injection_kind: str = "memory") -> dict:
    footer = _memory_injection_footer(injection_kind)
    content = f"{memory_context}\n\n{footer}" if footer else memory_context
    return {"role": "user", "content": content}


def _auto_surface_enabled(config: dict, conv: dict | None) -> bool:
    """Per-conversation override, else global surfacing.auto_surface_on_message."""
    if conv:
        cs = conv.get("settings") or {}
        if "auto_surface" in cs:
            return bool(cs["auto_surface"])
    surf = _surfacing_cfg(config)
    return bool(surf.get("auto_surface_on_message", False))


# ── Message-level throttle ────────────────────────────────────
_surface_counter: dict[str, int] = {}


def _surface_throttled(config: dict, conv_id: str, query: str) -> bool:
    """Return True if surfacing should fire on this message."""
    surf = _surfacing_cfg(config)
    freq = max(1, int(surf.get("surface_frequency", 3)))

    # Keyword messages always fire
    if surf.get("keyword_surface_enabled", True):
        kw_patterns = surf.get("query_patterns", {})
        retrospective = kw_patterns.get("retrospective", [])
        retrospective_v = kw_patterns.get("retrospective_verbs", [])
        all_kw = set(retrospective + retrospective_v)
        q = query.lower()
        if any(kw in q for kw in all_kw):
            _surface_counter[conv_id] = 0
            return True

    # Normal messages: every N
    count = _surface_counter.get(conv_id, 0) + 1
    _surface_counter[conv_id] = count
    return count % freq == 0


def _build_surfacing_ref(m: dict) -> dict:
    """Expose enough structure for UI preview + downstream continuity."""
    meta = m.get("metadata", {}) or {}
    preview = (m.get("preview") or m.get("content") or "").strip()
    if len(preview) > 280:
        preview = preview[:280] + "…"
    ref: dict[str, Any] = {
        "id": m.get("id", ""),
        "name": m.get("name") or meta.get("name") or m.get("id", ""),
        "about": m.get("about"),
        "ref": m.get("ref_match") or meta.get("ref"),
        "preview": preview,
        "surface_mode": m.get("surface_mode"),
        "anchor_node": m.get("anchor_node"),
        "node_range": m.get("node_range"),
        "node_count": m.get("node_count"),
        "context_window": m.get("context_window"),
    }
    nodes = m.get("timeline_nodes")
    if nodes:
        ref["timeline_nodes"] = nodes[:8]
    return ref


def _format_surfacing_line(m: dict) -> str:
    """Build one memory line for the LLM system context."""
    meta = m.get("metadata", {}) or {}
    raw = (m.get("content") or "").strip()
    extraction = m.get("extraction_sort")
    is_timeline = extraction == "timeline"
    is_narrative = extraction == "narrative" or m.get("surface_mode") in (
        "narrative", "continuity", "retrospective", "precise", "group", "persisted",
    )
    cap = 3200 if is_timeline else (2400 if is_narrative else (2000 if m.get("chain_id") else 300))
    body = raw if len(raw) <= cap else raw[:cap] + "…"

    if m.get("surface_mode") == "timeline_tail":
        about = m.get("about") or m.get("name") or "最近那段对话"
        cap = 2400
        body = raw if len(raw) <= cap else raw[:cap] + "…"
        return f"- 时间链尾端最近记忆「{about}」（供接续参考）：\n{body}"

    if m.get("surface_mode") in ("group", "persisted"):
        cap = 2800 if m.get("surface_mode") == "group" else 2400
        body = raw if len(raw) <= cap else raw[:cap] + "…"
        return f"- {body}"

    if m.get("surface_mode") in ("live_tail", "live_resume"):
        body = raw if len(raw) <= 2600 else raw[:2600] + "…"
        return f"- {body}"

    if m.get("surface_mode") == "narrative_resume":
        body = raw if len(raw) <= 2800 else raw[:2800] + "…"
        return f"- {body}"

    if is_narrative:
        about = m.get("about") or m.get("name") or meta.get("name") or "那段对话"
        anchor = m.get("anchor_node")
        nr = m.get("node_range") or ""
        nodes = m.get("timeline_nodes") or []
        order_hint = ""
        if anchor and nodes:
            order_hint = (
                f"\n  [内部顺序·锚点节点{anchor}，已调取上下文{nr}："
                f"{'→'.join(str(n.get('node_index')) for n in nodes if n.get('node_index') is not None)}]"
            )
        return f"- 让你想起了关于「{about}」的一段记忆：\n{body}{order_hint}"

    name = m.get("name") or meta.get("name") or m.get("id", "")
    ref_slug = m.get("ref_match") or meta.get("ref")
    prefix = ""
    if ref_slug:
        prefix += f"[ref:{ref_slug}] "
    if is_timeline:
        nr = m.get("node_range", "")
        ncount = m.get("node_count", "")
        prefix += f"[时间线·{ncount}节点·{nr}] "
    elif m.get("chain_id"):
        prefix += f"[链:{m['chain_id']}·{m.get('node_range', '')}] "
    return f"- {prefix}{name}: {body}"


def _recent_turn_buffer(conv: dict | None, n: int = 4) -> list[str]:
    """Last N dialogue turns for session-aware memory retrieval."""
    if not conv:
        return []
    msgs = conv.get("messages") or []
    turns: list[str] = []
    for m in msgs[-max(n * 2, 8):]:
        role = str(m.get("role") or "user")
        text = _normalize_user_text(m.get("content") or "")
        if not text:
            continue
        turns.append(f"{role}: {text[:240]}")
    return turns[-n:]


def _active_continuity(conv: dict | None, config: dict) -> dict | None:
    """Return chain continuity anchor if still within TTL (recent messages)."""
    if not conv:
        return None
    cont = conv.get("memory_continuity")
    if not isinstance(cont, dict):
        return None
    chains_cfg = config.get("chains", {}) or {}
    ttl = int(chains_cfg.get("continuity_ttl_messages", 8))
    msg_count = len(conv.get("messages") or [])
    anchored_at = int(cont.get("message_count") or 0)
    if msg_count - anchored_at > ttl:
        return None
    return cont


def _continuity_from_matches(matches: list[dict], message_count: int) -> dict | None:
    """Derive next chain anchor from surfaced hits."""
    best_end = 0
    chain_id = None
    ref = None
    topic_name = None
    for m in matches:
        nr = str(m.get("node_range") or "")
        cid = m.get("chain_id")
        if not cid and m.get("chain_ids"):
            cid = (m.get("chain_ids") or [None])[0]
        if not cid:
            continue

        end = 0
        anchor = m.get("anchor_node")
        if anchor is not None:
            try:
                end = int(anchor)
            except (TypeError, ValueError):
                end = 0
        if end <= 0 and "-" in nr:
            try:
                end = int(nr.split("-")[-1])
            except ValueError:
                continue
        if end <= 0:
            continue

        if end >= best_end:
            best_end = end
            chain_id = cid
            ref = m.get("ref_match") or (m.get("ref_matches") or [None])[0]
            nodes = m.get("timeline_nodes") or []
            if nodes:
                topic_name = nodes[-1].get("topic_name") or m.get("name")
            else:
                topic_name = m.get("name")
    if not chain_id or best_end <= 0:
        return None
    card_id = None
    for m in matches:
        if m.get("card_id") and m.get("surface_mode") not in ("timeline_tail",):
            card_id = m.get("card_id")
            break
    return {
        "chain_id": chain_id,
        "node_end": best_end,
        "card_id": card_id,
        "ref": ref,
        "topic_name": topic_name,
        "message_count": message_count,
        "updated_at": _utc_now(),
    }


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_THINK_TAG_RE = re.compile(
    r"<(thinking|think)>(.*?)</\1>",
    flags=re.DOTALL | re.IGNORECASE,
)


def _parse_thinking(text: str) -> tuple[str, str]:
    """Split raw assistant text into (thinking, visible_content) via think tags."""
    thinking_parts: list[str] = []
    visible = text
    for m in _THINK_TAG_RE.finditer(text):
        thinking_parts.append(m.group(2).strip())
    if thinking_parts:
        visible = _THINK_TAG_RE.sub("", text).strip()
    return ("\n\n".join(thinking_parts), visible)


def _next_think_open(s: str, start: int = 0) -> tuple[int, int] | None:
    lowered = s.lower()
    best: tuple[int, int] | None = None
    for tag in ("<thinking>", "<think>"):
        idx = lowered.find(tag, start)
        if idx != -1 and (best is None or idx < best[0]):
            best = (idx, len(tag))
    return best


def _next_think_close(s: str, start: int = 0) -> tuple[int, int] | None:
    lowered = s.lower()
    best: tuple[int, int] | None = None
    for tag in ("</thinking>", "</think>"):
        idx = lowered.find(tag, start)
        if idx != -1 and (best is None or idx < best[0]):
            best = (idx, len(tag))
    return best


def _obj_reasoning(obj: Any) -> str | None:
    """Extract reasoning_content / reasoning from a delta, message, or dict."""
    if obj is None:
        return None
    for key in ("reasoning_content", "reasoning"):
        raw = obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)
        if raw:
            text = str(raw)
            if text:
                return text
    extra = None if isinstance(obj, dict) else getattr(obj, "model_extra", None)
    if isinstance(extra, dict):
        for key in ("reasoning_content", "reasoning"):
            raw = extra.get(key)
            if raw:
                text = str(raw)
                if text:
                    return text
    return None


def _delta_reasoning_content(delta: Any) -> str | None:
    """Extract reasoning_content from a streaming delta (deepseek-reasoner etc.)."""
    return _obj_reasoning(delta)


def _resolve_thinking_and_content(
    full_text: str,
    reasoning_text: str,
    *,
    show_thinking: bool,
) -> tuple[str, str]:
    """
    Merge streamed reasoning_content (priority) with <thinking> tag fallback.
    Returns (thinking_for_storage, visible_content).
    """
    if not show_thinking:
        return "", full_text

    reasoning = (reasoning_text or "").strip()
    tag_thinking, tag_visible = _parse_thinking(full_text)

    if reasoning:
        saved = (tag_visible if tag_thinking else full_text).strip() or full_text
        return reasoning, saved

    if tag_thinking:
        return tag_thinking, tag_visible or full_text

    return "", full_text


class ConversationStore:
    """JSON-file backed conversation storage under buckets_dir."""

    def __init__(self, buckets_dir: str):
        self._path = os.path.join(buckets_dir, ".conversations.json")
        self._lock = asyncio.Lock()
        self._ensure_file()

    def _ensure_file(self) -> None:
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        if not os.path.exists(self._path):
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump({"conversations": []}, f, ensure_ascii=False, indent=2)

    async def _read(self) -> dict:
        async with self._lock:
            with open(self._path, "r", encoding="utf-8") as f:
                return json.load(f) or {"conversations": []}

    async def _write(self, data: dict) -> None:
        async with self._lock:
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

    async def list_summaries(self) -> list[dict]:
        data = await self._read()
        out = []
        for c in data.get("conversations", []):
            msgs = c.get("messages") or []
            last = msgs[-1] if msgs else {}
            out.append({
                "id": c["id"],
                "title": c.get("title") or "新对话",
                "created_at": c.get("created_at"),
                "updated_at": c.get("updated_at"),
                "preview": (last.get("content") or "")[:80],
                "message_count": len(msgs),
                **self._seed_summary_fields(c),
                **self._scope_summary_fields(c),
                **self._project_summary_fields(c),
            })
        out.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
        return out

    @staticmethod
    def _seed_summary_fields(c: dict) -> dict:
        segments = list(c.get("seeded_segment_groups") or [])
        seeded = list(c.get("seeded_card_ids") or [])
        if not segments and not seeded:
            return {}
        idx = int(c.get("seed_injected_index") or 0)
        if segments:
            return {
                "seeded_segment_count": len(segments),
                "seeded_card_count": len(seeded),
                "seed_phase_active": idx < len(segments),
            }
        return {
            "seeded_card_count": len(seeded),
            "seed_phase_active": idx < len(seeded),
        }

    @staticmethod
    def _scope_summary_fields(c: dict) -> dict:
        scope = c.get("memory_scope")
        if scope is None:
            return {}  # legacy — frontend defaults to "本地对话组"
        gids = list(scope.get("group_ids") or [])
        if not gids:
            return {"memory_group_id": None}  # explicit blank — frontend shows "未绑定"
        return {"memory_group_id": gids[0]}

    @staticmethod
    def _project_summary_fields(c: dict) -> dict:
        mode = str(c.get("mode") or "chat").strip().lower()
        if mode != "project":
            return {"mode": "chat"}
        from utils import normalize_project_id
        return {
            "mode": "project",
            "project_id": normalize_project_id(c.get("project_id")),
        }

    async def search(self, query: str, limit: int = 30) -> list[dict]:
        q = (query or "").strip().lower()
        if not q:
            return await self.list_summaries()
        data = await self._read()
        hits = []
        for c in data.get("conversations", []):
            title = (c.get("title") or "").lower()
            blob = title
            for m in c.get("messages") or []:
                blob += " " + (m.get("content") or "").lower()
            if q in blob:
                msgs = c.get("messages") or []
                last = msgs[-1] if msgs else {}
                hits.append({
                    "id": c["id"],
                    "title": c.get("title") or "新对话",
                    "updated_at": c.get("updated_at"),
                    "preview": (last.get("content") or "")[:80],
                    "message_count": len(msgs),
                    **self._seed_summary_fields(c),
                    **self._scope_summary_fields(c),
                    **self._project_summary_fields(c),
                })
        hits.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
        return hits[:limit]

    async def get(self, conv_id: str) -> dict | None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") == conv_id:
                return c
        return None

    async def create(
        self,
        title: str | None = None,
        *,
        seeded_card_ids: list[str] | None = None,
        seeded_segment_groups: list[str] | None = None,
        memory_group_ids: list[str] | None = None,
        mode: str = "chat",
        project_id: str = "",
    ) -> dict:
        now = _utc_now()
        conv: dict[str, Any] = {
            "id": uuid.uuid4().hex[:12],
            "title": (title or "").strip() or "新对话",
            "created_at": now,
            "updated_at": now,
            "messages": [],
            "settings": {"show_thinking": False, "depth": "standard"},
        }
        from card_store import CardStore
        from memory_group_store import normalize_group_id
        from memory_scope import (
            resolve_group_ids_from_cards,
            resolve_group_ids_from_segments,
        )

        scope_ids: list[str] = []

        if seeded_segment_groups or seeded_card_ids:
            def _resolve_seed() -> tuple[dict[str, Any], list[str]]:
                card_store = CardStore()
                updates: dict[str, Any] = {}
                resolved_scope: list[str] = []
                if seeded_segment_groups:
                    groups = [
                        str(g).strip() for g in seeded_segment_groups if str(g).strip()
                    ]
                    expanded = card_store.resolve_segments_to_card_ids(groups)
                    updates["seeded_segment_groups"] = groups
                    updates["seeded_card_ids"] = expanded
                    updates["seed_injected_index"] = 0
                    resolved_scope = resolve_group_ids_from_segments(card_store, groups)
                elif seeded_card_ids:
                    updates["seeded_card_ids"] = [
                        str(cid).strip() for cid in seeded_card_ids if str(cid).strip()
                    ]
                    updates["seed_injected_index"] = 0
                    resolved_scope = resolve_group_ids_from_cards(
                        card_store, updates["seeded_card_ids"],
                    )
                return updates, resolved_scope

            seed_updates, scope_ids = await asyncio.to_thread(_resolve_seed)
            conv.update(seed_updates)

        explicit_no_group = False
        if memory_group_ids is not None:
            explicit = [
                normalize_group_id(str(g))
                for g in memory_group_ids
                if normalize_group_id(str(g))
            ]
            if explicit:
                scope_ids = explicit
            else:
                explicit_no_group = True  # explicitly [] = no group

        if not scope_ids and not explicit_no_group:
            from memory_group_store import ensure_default_live_group, MemoryGroupStore

            default_group = ensure_default_live_group(MemoryGroupStore())
            scope_ids = [default_group["id"]]

        conv["memory_scope"] = {
            "group_ids": list(dict.fromkeys(scope_ids)),
        }
        mode_s = "project" if str(mode or "").strip().lower() == "project" else "chat"
        conv["mode"] = mode_s
        from utils import normalize_project_id
        from project_store import sanitize_project_id
        pid = sanitize_project_id(project_id) or normalize_project_id(project_id)
        conv["project_id"] = pid if mode_s == "project" else ""
        data = await self._read()
        data.setdefault("conversations", []).insert(0, conv)
        await self._write(data)
        return conv

    async def update_project_binding(
        self,
        conv_id: str,
        *,
        mode: str | None = None,
        project_id: str | None = None,
    ) -> dict | None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            if mode is not None:
                c["mode"] = "project" if str(mode).strip().lower() == "project" else "chat"
            if project_id is not None:
                from project_store import sanitize_project_id
                from utils import normalize_project_id
                c["project_id"] = sanitize_project_id(project_id) or normalize_project_id(project_id)
            c["updated_at"] = _utc_now()
            await self._write(data)
            return c
        return None

    async def update_seed_injected_index(self, conv_id: str, index: int) -> None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            if "seeded_card_ids" not in c and "seeded_segment_groups" not in c:
                return
            c["seed_injected_index"] = max(0, int(index))
            await self._write(data)
            return

    async def delete(self, conv_id: str) -> bool:
        data = await self._read()
        before = len(data.get("conversations", []))
        data["conversations"] = [c for c in data.get("conversations", []) if c.get("id") != conv_id]
        await self._write(data)
        return len(data["conversations"]) < before

    async def append_message(
        self,
        conv_id: str,
        role: str,
        content: str,
        thinking: str | None = None,
        memory_refs: list[dict] | None = None,
        attachments: list[dict] | None = None,
        tool_actions: list[dict] | None = None,
        timing: dict | None = None,
        trace: list[dict] | None = None,
    ) -> dict | None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            now = _utc_now()
            msg: dict[str, Any] = {
                "id": uuid.uuid4().hex[:10],
                "role": role,
                "content": content,
                "created_at": now,
            }
            if thinking:
                msg["thinking"] = thinking
            if memory_refs:
                msg["memory_refs"] = memory_refs
            if attachments:
                msg["attachments"] = attachments
            if tool_actions:
                msg["tool_actions"] = tool_actions
            if timing:
                msg["timing"] = timing
            if trace:
                msg["trace"] = trace
            c.setdefault("messages", []).append(msg)
            c["updated_at"] = now
            if role == "user" and c.get("title") == "新对话" and content.strip():
                c["title"] = content.strip()[:32] + ("…" if len(content.strip()) > 32 else "")
            await self._write(data)
            return msg
        return None

    async def update_message(
        self,
        conv_id: str,
        message_id: str,
        *,
        content: str | None = None,
        tool_actions: list[dict] | None = None,
        trace: list[dict] | None = None,
        clear_pending_tool_markup: bool = False,
    ) -> dict | None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            for m in c.get("messages") or []:
                if m.get("id") != message_id:
                    continue
                if content is not None:
                    m["content"] = content
                if tool_actions is not None:
                    m["tool_actions"] = tool_actions
                if trace is not None:
                    m["trace"] = trace
                if clear_pending_tool_markup:
                    m.pop("pending_tool_markup", None)
                c["updated_at"] = _utc_now()
                await self._write(data)
                return m
            return None
        return None

    async def update_settings(self, conv_id: str, settings: dict) -> dict | None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            cur = c.setdefault("settings", {})
            for k in ("show_thinking", "depth", "auto_surface", "max_output_tokens"):
                if k in settings:
                    cur[k] = settings[k]
            await self._write(data)
            return c
        return None

    async def update_title(self, conv_id: str, title: str) -> dict | None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            c["title"] = (title or "").strip() or "新对话"
            c["updated_at"] = _utc_now()
            await self._write(data)
            return c
        return None

    async def clear_messages(self, conv_id: str) -> dict | None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            c["messages"] = []
            c.pop("memory_continuity", None)
            c.pop("surface_state", None)
            c.pop("fresh_page_state", None)
            c.pop("live_chain_id", None)
            c.pop("seeded_card_ids", None)
            c.pop("seeded_segment_groups", None)
            c.pop("seed_injected_index", None)
            c["updated_at"] = _utc_now()
            await self._write(data)
            return c
        return None

    async def update_fresh_page_state(
        self,
        conv_id: str,
        state: dict | None,
        *,
        clear: bool = False,
    ) -> None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            if clear or not state:
                c.pop("fresh_page_state", None)
            else:
                c["fresh_page_state"] = state
            await self._write(data)
            return

    async def update_live_chain_id(self, conv_id: str, chain_id: str | None) -> None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            if chain_id:
                c["live_chain_id"] = chain_id
            else:
                c.pop("live_chain_id", None)
            await self._write(data)
            return

    async def update_memory_continuity(
        self,
        conv_id: str,
        continuity: dict | None,
    ) -> None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            if continuity:
                c["memory_continuity"] = continuity
            else:
                c.pop("memory_continuity", None)
            await self._write(data)
            return

    async def update_surface_state(
        self,
        conv_id: str,
        state: dict | None,
        *,
        clear: bool = False,
    ) -> None:
        data = await self._read()
        for c in data.get("conversations", []):
            if c.get("id") != conv_id:
                continue
            if clear or not state:
                c.pop("surface_state", None)
            else:
                c["surface_state"] = state
            await self._write(data)
            return


def _is_retrospective_q(surf: dict, query: str) -> bool:
    """Check if query contains retrospective intent keywords (always triggers surfacing)."""
    kw_patterns = surf.get("query_patterns", {})
    retrospective = kw_patterns.get("retrospective", [])
    retrospective_v = kw_patterns.get("retrospective_verbs", [])
    q = query.lower()
    return any(kw in q for kw in retrospective) or any(kw in q for kw in retrospective_v)


def _is_narrative_kind(m: dict) -> bool:
    """True if this match is a narrative resume / live tail / persisted — bypass distant limits."""
    return m.get("surface_mode") in (
        "narrative_resume", "live_tail", "live_resume", "persisted", "group", "timeline_tail",
    )


def _mg_in_scope(match: dict, scope_ids: set[str]) -> bool:
    """Check if a surfacing match belongs to any group in the conversation scope."""
    if not scope_ids:
        return True
    # Strict: only allow if the match explicitly belongs to one of the scope groups
    meta = match.get("metadata") or {}
    mg_fields = [
        str(meta.get("memory_group_id") or ""),
        str(match.get("memory_group_id") or ""),
    ]
    has_mg = any(f for f in mg_fields)
    if not has_mg:
        return False  # unowned memory → block in scoped conversation
    return any(f in scope_ids for f in mg_fields if f)


class ChatEngine:
    """LLM chat with memory retrieval + optional local memory tools."""

    def __init__(
        self,
        config: dict,
        store: ConversationStore,
        bucket_mgr,
        decay_engine,
        dehydrator,
        memory_service: "MemoryService | None" = None,
        embedding_engine=None,
        impression_store=None,       # v3: for emotional tracking
        cognitive_store=None,        # v3: for saving perception events
        ember_embedding=None,        # v3: card vector store
    ):
        self.config = config
        self.store = store
        self.bucket_mgr = bucket_mgr
        self.decay_engine = decay_engine
        self.dehydrator = dehydrator
        self.memory_service = memory_service
        self.embedding_engine = embedding_engine
        self.impression_store = impression_store
        self.cognitive_store = cognitive_store
        self.ember_embedding = ember_embedding
        dehy = config.get("dehydration", {})
        self.api_key = resolve_chat_api_key(config)
        self.model = dehy.get("model", "deepseek-chat")
        self.base_url = dehy.get("base_url", "https://api.deepseek.com/v1")
        self.client = (
            AsyncOpenAI(api_key=self.api_key, base_url=self.base_url, timeout=300.0)
            if self.api_key else None
        )

    @property
    def available(self) -> bool:
        return bool(self.client)

    def _is_local_ollama(self) -> bool:
        url = (self.base_url or "").lower()
        return "11434" in url or "localhost:11434" in url or "127.0.0.1:11434" in url

    async def _llm_create(self, kwargs: dict[str, Any], *, show_thinking: bool | None = None):
        """chat.completions.create with optional thinking extra_body and fallbacks."""
        call = dict(kwargs)
        extra = dict(call.get("extra_body") or {})
        if show_thinking is not None:
            extra["thinking"] = {"type": "enabled" if show_thinking else "disabled"}
        if self._is_local_ollama():
            # Qwen3.8 thinks by default; DeepSeek-style thinking{} is ignored by Ollama.
            extra["think"] = bool(show_thinking)
            extra["keep_alive"] = -1
        if extra:
            call["extra_body"] = extra
        try:
            return await self.client.chat.completions.create(**call)
        except TypeError:
            call.pop("extra_body", None)
            call.pop("stream_options", None)
            return await self.client.chat.completions.create(**call)
        except Exception as e:
            err = str(e).lower()
            retry_no_think = bool(call.get("extra_body")) and (
                "extra_body" in err
                or "unknown field" in err
                or "unrecognized" in err
                or ("thinking" in err and "invalid" in err)
            )
            if retry_no_think:
                logger.debug("retry LLM create without thinking extra_body: %s", e)
                call.pop("extra_body", None)
                return await self.client.chat.completions.create(**call)
            if call.get("stream_options") and "stream_options" in err:
                call.pop("stream_options", None)
                return await self.client.chat.completions.create(**call)
            raise

    async def create_seeded_conversation(
        self,
        card_ids: list[str] | None = None,
        *,
        segment_groups: list[str] | None = None,
        title: str | None = None,
    ) -> dict:
        """New conversation with seed memory injected in batches each turn."""
        if segment_groups:
            return await self.store.create(
                title=title,
                seeded_segment_groups=segment_groups,
            )
        return await self.store.create(title=title, seeded_card_ids=card_ids or [])

    async def _get_seed_injection(
        self,
        conv: dict | None,
    ) -> tuple[str, list[dict], dict] | None:
        """Return seed batch injection while seed_injected_index < seed queue length."""
        if not conv:
            return None

        from card_store import CardStore
        from card_surfacing import CardSurfacing

        segments: list[str] = list(conv.get("seeded_segment_groups") or [])
        idx = int(conv.get("seed_injected_index") or 0)

        if segments:
            if idx >= len(segments):
                return None
            surf = _surfacing_cfg(self.config)
            seg_batch = max(1, int(surf.get("seed_segment_batch_per_turn", 1)))
            batch_groups = segments[idx : idx + seg_batch]
        else:
            seeded: list[str] = list(conv.get("seeded_card_ids") or [])
            if not seeded or idx >= len(seeded):
                return None
            surf = _surfacing_cfg(self.config)
            batch_size = max(1, int(surf.get("seed_batch_per_turn", 2)))
            batch_ids = seeded[idx : idx + batch_size]
            batch_groups = None

        def _load_seed_batch() -> tuple[list[str], list[dict], list[dict], int]:
            card_store = CardStore(self.config)
            card_sf = CardSurfacing(self.config)
            blocks: list[str] = []
            refs: list[dict] = []
            matches: list[dict] = []
            new_index = idx

            if batch_groups is not None:
                for sg in batch_groups:
                    for card in card_store.cards_in_group(str(sg)):
                        hit = card_sf.pack_narrative_resume(card)
                        if not hit:
                            continue
                        blocks.append(hit["content"])
                        refs.append(_build_surfacing_ref(hit))
                        matches.append(hit)
                new_index = idx + len(batch_groups)
            else:
                for cid in batch_ids:
                    card = card_store.get(str(cid))
                    if not card:
                        continue
                    hit = card_sf.pack_narrative_resume(card)
                    if not hit:
                        continue
                    blocks.append(hit["content"])
                    refs.append(_build_surfacing_ref(hit))
                    matches.append(hit)
                new_index = idx + len(batch_ids)

            return blocks, refs, matches, new_index

        blocks, refs, matches, new_index = await asyncio.to_thread(_load_seed_batch)
        await self.store.update_seed_injected_index(
            str(conv.get("id") or ""),
            new_index,
        )

        if not blocks:
            return None

        ctx = "【种子上下文】\n" + "\n---\n".join(f"- {b}" for b in blocks)
        meta: dict = {
            "show_popup": False,
            "injection_kind": "seed",
            "new_surface_state": None,
            "clear_surface_state": False,
            "matches": matches,
        }
        return ctx, refs, meta

    async def _memory_context(
        self,
        query: str,
        conv: dict | None = None,
    ) -> tuple[str, list[dict], dict]:
        q = (query or "").strip()
        meta: dict = {"show_popup": False, "new_surface_state": None, "clear_surface_state": False}
        if not q:
            return "", [], meta

        if not _auto_surface_enabled(self.config, conv):
            return "", [], meta

        conv_id = str((conv or {}).get("id") or "")
        surf = _surfacing_cfg(self.config)
        min_chars = max(1, int(surf.get("min_query_chars", 6)))

        # ── Frequency throttle: keyword always, normal every N ──
        if not _surface_throttled(self.config, conv_id, q):
            if len(q) >= min_chars and not _is_retrospective_q(surf, q):
                return "", [], meta
        # ── Context dedup: skip cards already in recent turns ──
        ctx_turns = max(1, int(surf.get("skip_if_in_context_turns", 3)))
        recent_card_ids: set[str] = set()
        if conv:
            messages = conv.get("messages") or []
            for m in messages[-ctx_turns:]:
                refs_in_msg = m.get("memory_refs") or []
                for ref in refs_in_msg:
                    cid = ref.get("card_id") or ref.get("id") or ""
                    if cid:
                        recent_card_ids.add(cid)

        # ── Distant mode flag ──
        distant_mode = bool(surf.get("distant_mode_enabled", True))
        distant_header = str(surf.get("distant_header", "【相关记忆】"))
        distant_max = max(1, int(surf.get("max_distant_cards", 3)))
        distant_min_score = float(surf.get("distant_min_score", 0.55))
        continuity = _active_continuity(conv, self.config)
        if continuity and conv:
            from chain_surfacing import ChainSurfacing, is_continuation_query
            from card_surfacing import _score_card_title_labels

            cs_probe = ChainSurfacing(self.config)
            if cs_probe._use_cards():
                scored = cs_probe.card_sf.matching_cards(q)
                if scored and int(scored[0][0]) > 0:
                    card = scored[0][1]
                    new_id = str(card.get("id") or "")
                    cont_id = str(continuity.get("card_id") or "")
                    label_hit = _score_card_title_labels(card, q, self.config) >= 30
                    if cont_id and new_id and cont_id != new_id and (
                        int(scored[0][0]) >= 12 or label_hit
                    ):
                        continuity = None
                    elif cont_id and new_id == cont_id:
                        pass
                    else:
                        cont_end = int(continuity.get("node_end") or 0)
                        c_lo = int(card.get("node_start") or 0)
                        c_hi = int(card.get("node_end") or 0)
                        if int(scored[0][0]) >= 18 and (
                            cont_end < c_lo - 2 or cont_end > c_hi + 2
                        ):
                            continuity = None
            elif not is_continuation_query(q):
                topics = cs_probe._resolve_topics_from_query(q)
                if not topics:
                    topics = cs_probe._resolve_topics_from_chain_content(q)
                if topics:
                    cont_ref = str(continuity.get("ref") or "")
                    hit_refs = {str(t.get("ref") or "") for t in topics if t.get("ref")}
                    if cont_ref and hit_refs and cont_ref not in hit_refs:
                        continuity = None
                    else:
                        anchor = cs_probe._find_best_anchor(q, topics)
                        if anchor and int(anchor.get("match_score", 0)) >= 20:
                            cont_end = int(continuity.get("node_end") or 0)
                            anc_idx = int((anchor.get("node") or {}).get("index", 0))
                            if abs(anc_idx - cont_end) > 2:
                                continuity = None
        # Short messages: still surface if likely memory-related (keyword/ref/continuation)
        if len(q) < min_chars and not continuity:
            from memory_query import parse_active_query_command
            from memory_match import keywords_for_search, text_matches_query
            from ref_resolver import extract_ref_mentions
            from chain_surfacing import is_continuation_query

            if (
                parse_active_query_command(q)
                or extract_ref_mentions(q)
                or is_continuation_query(q)
                or any(
                    len(kw) >= 2
                    for kw in keywords_for_search(q, "fuzzy", config=self.config)
                )
            ):
                pass  # allow short keyword surfacing
            else:
                return "", [], meta

        msg_count = len(conv.get("messages") or []) if conv else 0
        top_k = max(1, min(int(surf.get("max_per_message", 3)), 6))
        min_score = float(
            surf.get("min_retrieval_score") or surf.get("min_cosine", 0.8)
        )

        from live_chain import LiveChainStore, live_chain_enabled
        from topic_mode import (
            build_fresh_page_state,
            format_fresh_page_injection,
            is_explicit_memory_thread,
            is_fresh_topic_request,
            is_light_opening,
            resolve_topic_mode,
            should_skip_card_surfacing,
            should_skip_session_augment,
        )

        conv_id = str((conv or {}).get("id") or "")
        topic_mode = resolve_topic_mode(q, conv, msg_count, self.config)
        meta["topic_mode"] = topic_mode
        if is_fresh_topic_request(q):
            meta["fresh_page_state"] = build_fresh_page_state(msg_count + 1)
            meta["clear_fresh_page"] = False
            meta["clear_surface_state"] = True
            meta["clear_memory_continuity"] = True
            continuity = None
        elif is_explicit_memory_thread(q):
            meta["clear_fresh_page"] = True
        else:
            meta["clear_fresh_page"] = False

        live_store = LiveChainStore(self.config) if live_chain_enabled(self.config) else None
        live_hit = None
        include_live = topic_mode != "memory_thread"
        if live_store and conv_id and include_live:
            live_hit = live_store.pack_tail_hit(conv_id, narrative_resume=False)

        skip_cards = should_skip_card_surfacing(topic_mode, self.config)
        if is_light_opening(q) and topic_mode != "memory_thread":
            skip_cards = True

        try:
            from memory_scope import attach_scope_to_surfacing_config
            from chain_surfacing import classify_query_intent

            surf_config = attach_scope_to_surfacing_config(self.config, conv)
            recent_turns = _recent_turn_buffer(conv)
            query_intent = classify_query_intent(
                q, self.config, conv, message_count=msg_count,
            )
            narrative_window = await select_narrative_window(
                q,
                conv,
                self.config,
                client=self.client,
                model=self.model,
                recent_turns=recent_turns,
                query_intent=query_intent,
            )
            logger.debug(
                "narrative window conv=%s before=%d after=%d source=%s reason=%s",
                conv_id or "?",
                narrative_window["before"],
                narrative_window["after"],
                narrative_window.get("source"),
                narrative_window.get("reason"),
            )
            from surface_state import get_surface_state

            surf_config["surfacing_session"] = {
                "recent_turns": recent_turns,
                "continuity": continuity,
                "surface_state": get_surface_state(conv) if not skip_cards else None,
                "message_count": msg_count,
                "topic_mode": topic_mode,
                "query_intent": query_intent.as_dict(),
                "narrative_window": {
                    "before": narrative_window["before"],
                    "after": narrative_window["after"],
                    "source": narrative_window.get("source"),
                },
            }

            matches: list[dict] = []
            if not skip_cards:
                matches = await self.bucket_mgr.search_for_surfacing(
                    q,
                    limit=max(top_k, 8),
                    config=surf_config,
                )

            archived = [
                m for m in matches
                if not m.get("live_chain")
                and m.get("surface_mode") not in ("live_tail", "live_resume")
            ]
            if topic_mode == "memory_thread":
                matches = archived[:1]
            elif live_hit:
                matches = [live_hit] + archived
            else:
                matches = archived
            # ── Memory scope filter: enforce conversation group isolation ──
            scope_ids: set[str] = set()
            has_scope = False
            if conv:
                scope = conv.get("memory_scope")
                if scope is not None:
                    has_scope = True
                    scope_ids = set(
                        str(x) for x in (scope.get("group_ids") or []) if str(x).strip()
                    )
            if has_scope:
                # Strict: empty scope = no memories. Non-empty scope = only matching groups.
                matches = [
                    m for m in matches
                    if scope_ids and _mg_in_scope(m, scope_ids)
                ] if scope_ids else []
            from memory_scope import memory_in_project_scope
            matches = [m for m in matches if memory_in_project_scope(m, conv)]
            policy = (surf_config.get("surfacing_session") or {}).get("_surface_policy") or {}
            meta["show_popup"] = bool(policy.get("show_popup", True))
            meta["new_surface_state"] = policy.get("new_state")
            meta["clear_surface_state"] = bool(policy.get("clear_state"))

            refs = []
            lines = []
            emotion_bits: list[str] = []
            for m in matches:
                score = float(m.get("retrieval_score") or 0.0)
                floor = min_score
                if m.get("card_id"):
                    floor = float(
                        surf.get("min_card_retrieval_score")
                        or surf.get("min_retrieval_score")
                        or 0.45
                    )
                if m.get("surface_mode") in (
                    "persisted", "group", "live_tail", "live_resume", "narrative_resume",
                ):
                    floor = 0.0
                if score < floor and m.get("surface_mode") != "timeline_tail":
                    continue
                # ── Context dedup: skip cards already in recent conversation ──
                cid = m.get("card_id") or m.get("id") or ""
                if cid and cid in recent_card_ids:
                    continue
                # ── Distant mode: lower score floor, capped by max_distant_cards ──
                if distant_mode and not _is_narrative_kind(m):
                    if score < distant_min_score:
                        continue
                    if len(lines) >= distant_max:
                        continue
                extraction = m.get("extraction_sort")
                lines.append(_format_surfacing_line(m))
                el = (m.get("emotion_line") or "").strip()
                if el and el not in emotion_bits:
                    emotion_bits.append(el)
                if meta["show_popup"]:
                    refs.append(_build_surfacing_ref(m))
                try:
                    touch_id = m.get("id")
                    nodes = m.get("timeline_nodes") or []
                    anchor = m.get("anchor_node")
                    if nodes and anchor is not None:
                        for tn in nodes:
                            if tn.get("node_index") == anchor:
                                touch_id = tn.get("bucket_id") or touch_id
                                break
                    elif nodes:
                        touch_id = nodes[-1].get("bucket_id") or touch_id
                    await self.bucket_mgr.touch(touch_id)
                except Exception:
                    pass
                if m.get("surface_mode") in (
                    "narrative_resume", "live_tail", "live_resume", "timeline_tail",
                ):
                    break
                if extraction in ("timeline", "narrative") and topic_mode != "memory_thread":
                    if any(
                        x.get("surface_mode") == "timeline_tail"
                        for x in matches[len(lines) :]
                    ):
                        continue
                    break
                if len(lines) >= top_k:
                    break

            from memory_scope import scope_group_ids_from_conv

            scope_ids = scope_group_ids_from_conv(conv) if conv else set()
            persona_group_id = next(iter(sorted(scope_ids)), None) if scope_ids else None

            injection_kind = "memory"
            if topic_mode == "fresh_page":
                lines.append(f"- {format_fresh_page_injection(self.config, persona_group_id)}")
                injection_kind = "fresh_page"
            elif any(m.get("surface_mode") == "narrative_resume" for m in matches):
                injection_kind = "narrative_resume"
            elif any(m.get("surface_mode") == "live_resume" for m in matches):
                injection_kind = "live_resume"
            elif any(m.get("surface_mode") == "live_tail" for m in matches):
                injection_kind = "live_tail"

            if not lines and is_light_opening(q) and topic_mode != "memory_thread":
                from topic_mode import format_persona_injection
                lines.append(f"- {format_persona_injection(self.config, persona_group_id)}")

            if not lines:
                # Path named in query still gets a bounded version log (no full memory).
                try:
                    from memory_scope import conversation_mode, conversation_project_id
                    from version_log import build_version_log_injection, extract_workspace_paths

                    pid = conversation_project_id(conv) if conv else ""
                    if conversation_mode(conv) == "project" and pid and extract_workspace_paths(q):
                        vlog = build_version_log_injection(
                            pid, self.config, texts=[q], around_ts=None,
                        )
                        if vlog:
                            meta["version_log"] = True
                            meta["injection_kind"] = "version_log"
                            return vlog, [], meta
                except Exception as e:
                    logger.debug("version_log-only inject skipped: %s", e)
                return "", [], meta
            chain_note = ""
            if topic_mode == "fresh_page":
                chain_note = ""
            elif any(m.get("surface_mode") in ("group", "persisted") for m in matches):
                chain_note = (
                    "（记忆组/存续态：先按摘要地图承接；仅当用户回溯、要细节或说继续时再展开正文。）\n"
                )
            elif any(m.get("continuity_bridge") for m in matches):
                chain_note = (
                    "（以下含与上轮记忆的接续；请像自然想起一样融入回应，"
                    "勿提及节点编号或链ID。）\n"
                )
            elif any(m.get("surface_mode") == "timeline_tail" for m in matches):
                chain_note = (
                    "（含时间链尾端最近记忆段，便于接续剧情；"
                    "与上文话题相关记忆一并自然融入，勿暴露卡片/节点编号。）\n"
                )
            elif any(m.get("extraction_sort") == "narrative" for m in matches):
                win = narrative_window
                chain_note = (
                    f"（本轮已按前文{win['before']}/后文{win['after']}节点窗口调取记忆；"
                    "顺序仅供你判断先后，回复时可说「想起了…」「当时你们聊到…」，"
                    "勿逐条列举或暴露节点/窗口数字。）\n"
                )
            elif any(m.get("extraction_sort") == "timeline" for m in matches):
                chain_note = (
                    "（以下为跨话题/跨链的全局时间线，节点已按发生顺序排列；"
                    "每条标注链ID与节点号，可追溯原始对话。）\n"
                )
            elif any(m.get("chain_id") for m in matches):
                chain_note = (
                    "（以下为对话链叙事摘要，含时序节点；"
                    "若用户追问具体细节再聚焦单节点。）\n"
                )
            extra_emotion = ""
            if emotion_bits:
                extra_emotion = "\n【情感线索】\n" + "\n".join(f"- {e}" for e in emotion_bits) + "\n"
            header = distant_header + "\n" if distant_mode else "【浮现记忆】\n"
            if topic_mode == "fresh_page":
                header = "【会话上下文】\n"
            elif injection_kind == "narrative_resume":
                header = "【记忆续写】\n"
            elif injection_kind in ("live_tail", "live_resume"):
                header = "【当前会话】\n"
            elif not distant_mode:
                header = "【浮现记忆】\n"

            ctx = header + chain_note + "\n".join(lines) + extra_emotion
            # On-demand file version timeline when surfaced text mentions workspace paths.
            try:
                from memory_scope import conversation_mode, conversation_project_id
                from version_log import build_version_log_injection, extract_workspace_paths

                pid = conversation_project_id(conv) if conv else ""
                if conversation_mode(conv) == "project" and pid:
                    probe_bits = [q]
                    for m in matches:
                        for key in (
                            "content", "preview", "excerpt", "title", "summary",
                            "name", "about", "extraction_text",
                        ):
                            val = m.get(key)
                            if isinstance(val, str) and val.strip():
                                probe_bits.append(val)
                        for ref_key in ("source_path", "path", "file_path", "workspace_path"):
                            val = m.get(ref_key)
                            if isinstance(val, str) and val.strip():
                                probe_bits.append(val)
                    # Only attach when a path actually appears (not every project turn).
                    if extract_workspace_paths(*probe_bits):
                        around = None
                        for m in matches:
                            for key in ("created_at", "updated", "updated_at", "ts"):
                                if m.get(key):
                                    around = str(m.get(key))
                                    break
                            if around:
                                break
                        vlog = build_version_log_injection(
                            pid,
                            self.config,
                            texts=probe_bits,
                            around_ts=around,
                        )
                        if vlog:
                            ctx = ctx + "\n\n" + vlog
                            meta["version_log"] = True
            except Exception as e:
                logger.debug("version_log inject skipped: %s", e)

            meta["matches"] = matches
            meta["injection_kind"] = injection_kind
            if topic_mode == "fresh_page":
                meta["show_popup"] = False
                refs = []
            return ctx, refs, meta
        except Exception as e:
            logger.warning(f"memory context retrieval failed: {e}")
            return "", [], meta

    def _format_profile_block(self, imp) -> str:
        """把 ImpressionMemory 渲染成自然语言用户画像块，注入 system。

        与 persona 的【语气锚点】区分：persona 约束「怎么说」，
        画像陈述「用户是谁」。基础信息（姓名/年龄/性别/职业）直接结构化列出，
        其余信息（居住/关系/宠物等）由 content 自然语言承载。
        """
        lines: list[str] = []
        name = str(getattr(imp, "name", None) or "").strip()
        age = str(getattr(imp, "age", None) or "").strip()
        gender = str(getattr(imp, "gender", None) or "").strip()
        occ = str(getattr(imp, "occupation", None) or "").strip()
        content = str(getattr(imp, "content", None) or "").strip()
        if name:
            lines.append(f"姓名：{name}")
        if age:
            lines.append(f"年龄：{age}")
        if gender:
            lines.append(f"性别：{gender}")
        if occ:
            lines.append(f"职业：{occ}")
        if content:
            lines.append(content)
        if not lines:
            return ""
        return "【用户画像】\n" + "\n".join(lines)

    def _build_messages(
        self,
        conv: dict,
        user_content: str,
        memory_context: str,
        show_thinking: bool,
        depth: str,
        plain_user: str = "",
        injection_kind: str = "memory",
        profile_block: str = "",
    ) -> list[dict]:
        system = SYSTEM_BASE
        if profile_block:
            system += "\n\n" + profile_block
        from memory_scope import conversation_mode, conversation_project_id
        pid = conversation_project_id(conv)
        if conversation_mode(conv) == "project" and pid:
            system += "\n\n" + PROJECT_SYSTEM.replace("{pid}", pid)
        if depth == "deep":
            system += "\n请深入分析，给出有层次的回答。"
        if show_thinking:
            system += f"\n\n{THINKING_INSTRUCTION}"

        messages: list[dict] = [{"role": "system", "content": system}]
        history: list[dict] = []
        for m in conv.get("messages") or []:
            role = m.get("role")
            if role in ("user", "assistant"):
                history.append({"role": role, "content": m.get("content") or ""})

        # If history already ends with the same user turn, do not append again.
        plain = (plain_user or _normalize_user_text(user_content)).strip()
        if history and history[-1].get("role") == "user" and plain:
            if _normalize_user_text(history[-1].get("content", "")) == plain:
                history = history[:-1]

        gap_turns = int(_surfacing_cfg(self.config).get("history_gap_turns", 1))
        if memory_context:
            older, recent = _split_history_for_surfacing(history, gap_turns)
            messages.extend(older)
            messages.append(_memory_injection_message(memory_context, injection_kind=injection_kind))
            messages.extend(recent)
            messages.append({"role": "user", "content": user_content})
        else:
            messages.extend(history)
            messages.append({"role": "user", "content": user_content})

        messages, _ = _collapse_duplicate_user_messages(messages)
        return messages

    def _context_usage(self, messages: list[dict]) -> dict:
        from context_budget import context_usage_payload
        return context_usage_payload(messages, self.config, self.model)

    # ── v3: Real-time Emotional Perception ──────────────────────

    async def _perceive(self, user_text: str, conv: dict | None = None) -> dict:
        """轻量 LLM 感知用户情绪。返回 PerceptionOutput-compatible dict。"""
        if not self.available or len(user_text) < 4:
            return {}
        prompt = (
            "分析用户的情绪状态。只输出 JSON：\n"
            '{"emotional_state":{"valence":-1~1,"arousal":0~1,"dominance":-1~1,"certainty":0~1,"social_orientation":"self|other|object|none"},"intent":"question|request|statement|emotional_expression|other","urgency":0~1,"implicit_needs":["need1","need2"]}\n\n'
            f"用户消息：{user_text[:600]}"
        )
        try:
            resp = await self.client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=150,
                temperature=0.1,
            )
            if resp.choices:
                import json as _json
                return _json.loads(resp.choices[0].message.content or "{}")
        except Exception as e:
            logger.debug(f"_perceive failed: {e}")
        return {}

    async def _track_emotion(self, perception: dict, conv_id: str, user_id: str = "default") -> None:
        """存储情绪事件并更新用户画像。"""
        if not perception or not self.cognitive_store:
            return
        try:
            from ember_types import EmotionalState, EventLogEntry
            es = EmotionalState(
                valence=float(perception.get("emotional_state", {}).get("valence", 0)),
                arousal=float(perception.get("emotional_state", {}).get("arousal", 0.5)),
                dominance=float(perception.get("emotional_state", {}).get("dominance", 0)),
                certainty=float(perception.get("emotional_state", {}).get("certainty", 0.5)),
                social_orientation=perception.get("emotional_state", {}).get("social_orientation", "none"),
            )
            # Save event
            entry = EventLogEntry(
                user_id=user_id,
                message=f"perception:{conv_id}",
                reply=str(perception),
                category="personal",
                importance=0.3,
            )
            await self.cognitive_store.save_event(entry)
            # Update impression with running emotional average
            if self.impression_store:
                imp = await self.impression_store.get_impression(user_id)
                if imp:
                    current_cs = dict(imp.confidence_scores or {})
                    n = int(current_cs.get("emotion_count", 0))
                    for key in ("valence_avg", "arousal_avg"):
                        old = float(current_cs.get(key, 0))
                        new_val = es.valence if key == "valence_avg" else es.arousal
                        current_cs[key] = round((old * n + new_val) / (n + 1), 3)
                    current_cs["emotion_count"] = n + 1
                    imp.confidence_scores = current_cs
                    await self.impression_store.save_impression(imp)
                    # ── Vectorize emotional state for similarity search ──
                    if self.cognitive_store:
                        await self.cognitive_store.store_emotion(conv_id, es)
        except Exception as e:
            logger.debug(f"_track_emotion failed: {e}")

    async def _emotion_adjusted_params(self, query: str, conv_id: str, base_params: dict) -> dict:
        """根据用户情绪状态调整 retrieval / response 参数。"""
        try:
            import json
            # Quick perception call
            perception = await self._perceive(query)
            if perception:
                emotional = perception.get("emotional_state", {})
                valence = float(emotional.get("valence", 0))
                arousal = float(emotional.get("arousal", 0.5))
                # Adjust distant card count based on emotional state
                if valence < -0.3:
                    base_params.setdefault("max_distant_cards", 1)  # fewer when upset
                elif arousal > 0.7:
                    base_params.setdefault("max_distant_cards", 5)  # more when excited
                # Track for long-term learning
                await self._track_emotion(perception, conv_id)
        except Exception:
            pass
        return base_params

    async def _run_tool_loop(
        self,
        messages: list[dict],
        params: dict,
        *,
        conv: dict | None = None,
        show_thinking: bool = False,
    ) -> AsyncIterator[dict]:
        """Yield SSE-ready tool events; last event is ``{"_result": {...}}``."""
        tool_actions: list[dict] = []
        trace: list[dict] = []
        if not self.memory_service:
            yield {"_result": {"messages": messages, "tool_actions": tool_actions, "trace": trace}}
            return

        from memory_scope import conversation_mode, conversation_project_id
        from file_workspace import (
            FILE_TOOLS, FILE_TOOL_NAMES, FileWorkspace, FileWorkspaceError, parse_tool_args,
        )
        from reindex import REINDEX_TOOLS, REINDEX_TOOL_NAMES, execute_reindex
        from agent_experiment import EXPERIMENT_TOOLS, EXPERIMENT_TOOL_NAMES, execute_experiment_tool
        from tool_markup import looks_like_tool_markup, parse_tool_markup

        pid = conversation_project_id(conv)
        mode = conversation_mode(conv)
        tools = list(CHAT_TOOLS)
        project_ready = mode == "project" and bool(pid)
        if project_ready:
            tools = tools + FILE_TOOLS + REINDEX_TOOLS + EXPERIMENT_TOOLS

        async def _dispatch_project_tool(name: str, tool_args: dict) -> str:
            if name in FILE_TOOL_NAMES:
                ws = FileWorkspace(pid, self.config)
                return ws.execute(name, tool_args)
            if name in REINDEX_TOOL_NAMES:
                ms = self.memory_service
                return await execute_reindex(
                    name,
                    tool_args,
                    card_store=getattr(ms, "card_store", None),
                    ember_embedding=self.ember_embedding,
                    bucket_mgr=self.bucket_mgr,
                    embedding_engine=self.embedding_engine,
                )
            if name in EXPERIMENT_TOOL_NAMES:
                ws = FileWorkspace(pid, self.config)

                async def _inner(step_name: str, step_args: dict) -> str:
                    return await _dispatch_project_tool(step_name, step_args)

                return await execute_experiment_tool(
                    name, tool_args, workspace=ws, execute_tool=_inner,
                )
            mem_args = dict(tool_args)
            mem_args["project_id"] = pid or ""
            mem_args["_isolate_projects"] = True
            return await self.memory_service.execute_tool(name, mem_args)

        usage_acc: dict[str, int] = {}
        hit_cap = False
        for round_i in range(MAX_TOOL_ROUNDS):
            tool_kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "tools": tools,
                "tool_choice": "auto",
                "temperature": params["temperature"],
            }
            cap = params.get("max_tokens")
            if cap:
                tool_kwargs["max_tokens"] = min(int(cap), 2048)
            else:
                tool_kwargs["max_tokens"] = 2048
            comp = await self._llm_create(tool_kwargs, show_thinking=show_thinking)
            _add_usage(usage_acc, _usage_from(getattr(comp, "usage", None)))
            choice = comp.choices[0].message
            if show_thinking:
                round_reason = _obj_reasoning(choice) or _obj_reasoning(comp.choices[0])
                if round_reason:
                    yield {"type": "reasoning", "content": round_reason}
                    if trace and trace[-1].get("type") == "thinking":
                        trace[-1]["content"] = str(trace[-1].get("content") or "") + round_reason
                    else:
                        trace.append({"type": "thinking", "content": round_reason})
            calls: list[dict] = []
            if choice.tool_calls:
                for tc in choice.tool_calls:
                    fn = tc.function
                    args = parse_tool_args(fn.arguments or "{}")
                    calls.append({"id": tc.id, "name": fn.name, "arguments": args})
                messages.append(choice.model_dump(exclude_none=True))
            else:
                content_text = str(getattr(choice, "content", None) or "")
                markup_calls = parse_tool_markup(content_text)
                if not markup_calls:
                    # Model finished tooling with a normal answer — keep it.
                    final_text = content_text.strip()
                    if final_text and not looks_like_tool_markup(final_text):
                        messages.append({"role": "assistant", "content": final_text})
                        yield {"_result": {
                            "messages": messages,
                            "tool_actions": tool_actions,
                            "trace": trace,
                            "usage": usage_acc,
                            "hit_cap": hit_cap,
                            "final_text": final_text,
                        }}
                        return
                    break
                for i, parsed in enumerate(markup_calls):
                    calls.append({
                        "id": f"dsml_{uuid.uuid4().hex[:8]}_{i}",
                        "name": parsed["name"],
                        "arguments": dict(parsed.get("arguments") or {}),
                    })
                messages.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": c["id"],
                            "type": "function",
                            "function": {
                                "name": c["name"],
                                "arguments": json.dumps(c["arguments"], ensure_ascii=False),
                            },
                        }
                        for c in calls
                    ],
                })

            if round_i == MAX_TOOL_ROUNDS - 1:
                hit_cap = True

            for c in calls:
                name = c["name"]
                args = c["arguments"] if isinstance(c["arguments"], dict) else {}
                yield {"type": "tool", "name": name, "status": "running"}
                project_tool = (
                    name in FILE_TOOL_NAMES
                    or name in REINDEX_TOOL_NAMES
                    or name in EXPERIMENT_TOOL_NAMES
                )
                if project_tool and not project_ready:
                    result = "该工具仅在已绑定项目的项目模式下可用。"
                elif project_tool:
                    try:
                        result = await _dispatch_project_tool(name, args)
                    except FileWorkspaceError as e:
                        result = f"文件工具失败: {e}"
                else:
                    tool_args = dict(args)
                    tool_args["project_id"] = pid or ""
                    tool_args["_isolate_projects"] = True
                    result = await self.memory_service.execute_tool(name, tool_args)
                preview = result[:500]
                tool_actions.append({"name": name, "result": preview})
                trace.append({
                    "type": "tool",
                    "name": name,
                    "result": preview,
                    "status": "done",
                })
                yield {
                    "type": "tool",
                    "name": name,
                    "status": "done",
                    "result": preview,
                }
                messages.append({
                    "role": "tool",
                    "tool_call_id": c["id"],
                    "content": result,
                })
        if hit_cap:
            messages.append({
                "role": "user",
                "content": (
                    "请停止调用工具，根据已有结果用自然语言直接回答用户，"
                    "不要输出 DSML、tool_calls 或 invoke 标记。"
                ),
            })
        yield {"_result": {
            "messages": messages,
            "tool_actions": tool_actions,
            "trace": trace,
            "usage": usage_acc,
            "hit_cap": hit_cap,
        }}

    async def stream_reply(
        self,
        conv_id: str,
        user_content: str,
        show_thinking: bool = False,
        depth: str = "standard",
        attachments: list[dict] | None = None,
        client_message_id: str | None = None,
        max_output_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        """Yield SSE lines (data: {...}\\n\\n)."""
        if not self.available:
            yield _sse({"type": "error", "error": "LLM API 未配置，请在 .env 设置 REVERIE_API_KEY"})
            return

        conv = await self.store.get(conv_id)
        if not conv:
            yield _sse({"type": "error", "error": "对话不存在"})
            return

        content = (user_content or "").strip()
        if not content and not attachments:
            yield _sse({"type": "error", "error": "消息不能为空"})
            return

        # Idempotency: block proxy/VPN duplicate POST of same content within a few seconds
        global _recent_send_fp
        fp_base = f"{conv_id}:{content}"
        if client_message_id:
            fp_base += f":{client_message_id}"
        fp = hashlib.sha256(fp_base.encode("utf-8")).hexdigest()[:20]
        now = time.time()
        stale = [k for k, t in _recent_send_fp.items() if now - t > _SEND_DEDUP_SECONDS * 3]
        for k in stale:
            _recent_send_fp.pop(k, None)
        if fp in _recent_send_fp and now - _recent_send_fp[fp] < _SEND_DEDUP_SECONDS:
            logger.warning(f"duplicate send suppressed conv={conv_id} fp={fp}")
            yield _sse({
                "type": "warn",
                "message": "检测到重复发送请求（可能是网络重试），已忽略第二条。",
            })
            yield _sse({"type": "done", "content": "", "message_id": None})
            return
        _recent_send_fp[fp] = now

        depth = depth if depth in DEPTH_PARAMS else "standard"
        params = dict(DEPTH_PARAMS[depth])
        try:
            requested = int(max_output_tokens) if max_output_tokens is not None else 0
        except (TypeError, ValueError):
            requested = 0
        if requested > 0:
            params["max_tokens"] = max(256, min(ABSOLUTE_MAX_OUTPUT_TOKENS, requested))
        else:
            # 0 = unlimited: do not send max_tokens (depth 2048 was the silent cutoff).
            params["max_tokens"] = None

        llm_content = content
        if attachments:
            from attachment_store import format_attachments_for_llm

            file_ctx = format_attachments_for_llm(
                self.config.get("buckets_dir", "buckets"),
                attachments,
            )
            if file_ctx:
                llm_content = f"{content}\n\n{file_ctx}".strip()
            else:
                names = ", ".join(a.get("filename") or a.get("id", "") for a in attachments)
                llm_content = f"{content}\n\n[用户附件: {names}]"
        llm_content = f"{llm_content}\n\n[meta·t={_time_annotation()}]"

        from memory_query import active_memory_query, format_query_results, parse_active_query_command

        active_kw = parse_active_query_command(content)
        if active_kw:
            await self.store.append_message(conv_id, "user", content)
            try:
                results = await active_memory_query(
                    active_kw,
                    self.config,
                    self.bucket_mgr,
                    self.embedding_engine,
                    limit=30,
                )
                reply = format_query_results(active_kw, results)
            except Exception as e:
                logger.warning(f"active query failed: {e}")
                reply = f"查询失败：{e}"
            msg = await self.store.append_message(conv_id, "assistant", reply)
            yield _sse({
                "type": "done",
                "message_id": msg.get("id") if msg else None,
                "content": reply,
                "query_mode": True,
            })
            return

        t_start = time.perf_counter()
        timing: dict[str, int] = {}

        yield _sse({"type": "status", "phase": "memory"})
        t_mem = time.perf_counter()
        seed_out = await self._get_seed_injection(conv)
        if seed_out:
            mem_ctx, mem_refs, mem_meta = seed_out
        else:
            mem_ctx, mem_refs, mem_meta = await self._memory_context(content, conv=conv)
        timing["memory_ms"] = round((time.perf_counter() - t_mem) * 1000)
        if mem_ctx:
            logger.info(
                "surfacing injected conv=%s ctx_chars=%d refs=%d popup=%s",
                conv_id,
                len(mem_ctx),
                len(mem_refs),
                mem_meta.get("show_popup"),
            )
        if mem_refs and mem_meta.get("show_popup", True):
            yield _sse({"type": "memory", "items": mem_refs})

        msg_count = len(conv.get("messages") or [])
        mem_matches = mem_meta.get("matches") or []
        if mem_meta.get("new_surface_state"):
            await self.store.update_surface_state(conv_id, mem_meta["new_surface_state"])
        elif mem_meta.get("clear_surface_state"):
            await self.store.update_surface_state(conv_id, None, clear=True)

        if mem_meta.get("fresh_page_state"):
            await self.store.update_fresh_page_state(conv_id, mem_meta["fresh_page_state"])
        elif mem_meta.get("clear_fresh_page"):
            await self.store.update_fresh_page_state(conv_id, None, clear=True)

        if mem_meta.get("clear_memory_continuity"):
            await self.store.update_memory_continuity(conv_id, None)
        else:
            continuity = _continuity_from_matches(mem_matches, msg_count)
            if continuity:
                await self.store.update_memory_continuity(conv_id, continuity)
            elif mem_matches and not any(m.get("live_chain") for m in mem_matches):
                await self.store.update_memory_continuity(conv_id, None)

        # Build LLM context BEFORE persisting user turn — append_message then reload
        # would duplicate the user message (history + llm_content append).
        # ── 用户画像注入：user_id 固定 "default"（后续可改为会话级）──
        profile_block = ""
        try:
            if self.impression_store:
                imp = await self.impression_store.get_impression("default")
                if imp:
                    profile_block = self._format_profile_block(imp)
        except Exception as e:
            logger.debug(f"profile inject skipped: {e}")
        messages = self._build_messages(
            conv,
            llm_content,
            mem_ctx,
            show_thinking,
            depth,
            plain_user=content,
            injection_kind=str(mem_meta.get("injection_kind") or "memory"),
            profile_block=profile_block,
        )
        messages, had_dup = _collapse_duplicate_user_messages(messages)
        if had_dup:
            logger.warning(f"collapsed duplicate user messages conv={conv_id}")
            yield _sse({
                "type": "warn",
                "message": "检测到本条消息在上下文中重复，已合并为一条再处理。",
            })

        user_msg = await self.store.append_message(
            conv_id, "user", content, attachments=attachments or None,
        )
        tool_actions: list[dict] = []
        ctx_usage = self._context_usage(messages)
        yield _sse({"type": "context", **ctx_usage})

        try:
            token_usage: dict[str, int] = {}
            yield _sse({"type": "status", "phase": "tools"})
            t_tools = time.perf_counter()
            reasoning_text = ""
            reply_trace: list[dict] = []
            tool_final_text = ""
            async for ev in self._run_tool_loop(
                messages, params, conv=conv, show_thinking=show_thinking,
            ):
                if "_result" in ev:
                    packed = ev["_result"]
                    if isinstance(packed, dict):
                        messages = packed.get("messages") or messages
                        tool_actions = packed.get("tool_actions") or []
                        reply_trace = list(packed.get("trace") or reply_trace)
                        _add_usage(token_usage, packed.get("usage") or {})
                        tool_final_text = str(packed.get("final_text") or "")
                    else:
                        messages, tool_actions = packed
                else:
                    if show_thinking and ev.get("type") == "reasoning" and ev.get("content"):
                        reasoning_text += ev["content"]
                    yield _sse(ev)
            timing["tools_ms"] = round((time.perf_counter() - t_tools) * 1000)
            ctx_usage = self._context_usage(messages)
            yield _sse({"type": "context", **ctx_usage})

            yield _sse({"type": "status", "phase": "llm"})
            from tool_markup import looks_like_tool_markup, parse_tool_markup, strip_tool_markup
            from memory_scope import conversation_mode, conversation_project_id
            from file_workspace import (
                FILE_TOOLS, FILE_TOOL_NAMES, FileWorkspace, FileWorkspaceError, parse_tool_args,
            )
            from reindex import REINDEX_TOOLS, REINDEX_TOOL_NAMES, execute_reindex
            from agent_experiment import EXPERIMENT_TOOLS, EXPERIMENT_TOOL_NAMES, execute_experiment_tool

            def _hold_markup(buf: str) -> bool:
                if not looks_like_tool_markup(buf):
                    return False
                if parse_tool_markup(buf):
                    return True
                return not strip_tool_markup(buf).strip()

            pid = conversation_project_id(conv)
            mode = conversation_mode(conv)
            project_ready = mode == "project" and bool(pid)
            stream_tools = list(CHAT_TOOLS)
            if project_ready and self.memory_service:
                stream_tools = stream_tools + FILE_TOOLS + REINDEX_TOOLS + EXPERIMENT_TOOLS

            async def _dispatch_project_tool(name: str, tool_args: dict) -> str:
                if name in FILE_TOOL_NAMES:
                    return FileWorkspace(pid, self.config).execute(name, tool_args)
                if name in REINDEX_TOOL_NAMES:
                    ms = self.memory_service
                    return await execute_reindex(
                        name,
                        tool_args,
                        card_store=getattr(ms, "card_store", None),
                        ember_embedding=self.ember_embedding,
                        bucket_mgr=self.bucket_mgr,
                        embedding_engine=self.embedding_engine,
                    )
                if name in EXPERIMENT_TOOL_NAMES:
                    ws = FileWorkspace(pid, self.config)

                    async def _inner(step_name: str, step_args: dict) -> str:
                        return await _dispatch_project_tool(step_name, step_args)

                    return await execute_experiment_tool(
                        name, tool_args, workspace=ws, execute_tool=_inner,
                    )
                mem_args = dict(tool_args)
                mem_args["project_id"] = pid or ""
                mem_args["_isolate_projects"] = True
                return await self.memory_service.execute_tool(name, mem_args)

            async def _run_calls(calls: list[dict]):
                for c in calls:
                    name = c["name"]
                    args = c["arguments"] if isinstance(c["arguments"], dict) else {}
                    yield _sse({"type": "tool", "name": name, "status": "running"})
                    project_tool = (
                        name in FILE_TOOL_NAMES
                        or name in REINDEX_TOOL_NAMES
                        or name in EXPERIMENT_TOOL_NAMES
                    )
                    try:
                        if project_tool and not project_ready:
                            result = "该工具仅在已绑定项目的项目模式下可用。"
                        elif project_tool:
                            result = await _dispatch_project_tool(name, args)
                        elif self.memory_service:
                            tool_args = dict(args)
                            tool_args["project_id"] = pid or ""
                            tool_args["_isolate_projects"] = True
                            result = await self.memory_service.execute_tool(name, tool_args)
                        else:
                            result = "记忆工具不可用"
                    except FileWorkspaceError as e:
                        result = f"文件工具失败: {e}"
                    except Exception as e:
                        logger.warning("tool exec failed name=%s: %s", name, e)
                        result = f"工具执行失败: {e}"
                    preview = result[:500]
                    tool_actions.append({"name": name, "result": preview})
                    reply_trace.append({
                        "type": "tool",
                        "name": name,
                        "result": preview,
                        "status": "done",
                    })
                    yield _sse({
                        "type": "tool",
                        "name": name,
                        "status": "done",
                        "result": preview,
                    })
                    messages.append({
                        "role": "tool",
                        "tool_call_id": c["id"],
                        "content": result,
                    })

            full_text = ""
            think_buffer = ""
            in_think_tag = False
            t_llm = time.perf_counter()
            first_out = True
            finish_reason = None
            pending_markup: dict[str, Any] | None = None

            # Tool loop already produced a clean final answer — replay as tokens.
            if tool_final_text:
                full_text = tool_final_text
                timing["llm_first_token_ms"] = 0
                timing["llm_ms"] = 0
                if not show_thinking:
                    yield _sse({"type": "token", "content": full_text})
                else:
                    yield _sse({"type": "token", "content": full_text})
            else:
                for answer_round in range(MAX_ANSWER_TOOL_ROUNDS):
                    full_text = ""
                    think_buffer = ""
                    in_think_tag = False
                    first_out = True
                    finish_reason = None
                    tc_buf: dict[int, dict[str, str]] = {}

                    stream_kwargs: dict[str, Any] = {
                        "model": self.model,
                        "messages": messages,
                        "stream": True,
                        "temperature": params["temperature"],
                    }
                    if stream_tools and self.memory_service:
                        stream_kwargs["tools"] = stream_tools
                        stream_kwargs["tool_choice"] = "auto"
                    if params.get("max_tokens"):
                        stream_kwargs["max_tokens"] = params["max_tokens"]

                    async def _pump_stream(stream):
                        nonlocal full_text, reasoning_text, think_buffer, in_think_tag
                        nonlocal first_out, finish_reason, token_usage, reply_trace, tc_buf
                        async for chunk in stream:
                            piece = _usage_from(getattr(chunk, "usage", None))
                            if piece:
                                _add_usage(token_usage, piece)
                            if not getattr(chunk, "choices", None):
                                continue
                            choice0 = chunk.choices[0]
                            fr = getattr(choice0, "finish_reason", None)
                            if fr:
                                finish_reason = fr
                            delta = choice0.delta
                            if delta is not None:
                                for tc in getattr(delta, "tool_calls", None) or []:
                                    idx = int(getattr(tc, "index", 0) or 0)
                                    slot = tc_buf.setdefault(
                                        idx, {"id": "", "name": "", "arguments": ""},
                                    )
                                    if getattr(tc, "id", None):
                                        slot["id"] = str(tc.id)
                                    fn = getattr(tc, "function", None)
                                    if fn is not None:
                                        if getattr(fn, "name", None):
                                            slot["name"] = str(fn.name)
                                        arg_part = getattr(fn, "arguments", None)
                                        if arg_part:
                                            slot["arguments"] += str(arg_part)
                            reasoning_delta = _delta_reasoning_content(delta)
                            if reasoning_delta and show_thinking:
                                reasoning_text += reasoning_delta
                                if reply_trace and reply_trace[-1].get("type") == "thinking":
                                    reply_trace[-1]["content"] = (
                                        str(reply_trace[-1].get("content") or "") + reasoning_delta
                                    )
                                else:
                                    reply_trace.append({"type": "thinking", "content": reasoning_delta})
                                yield _sse({"type": "reasoning", "content": reasoning_delta})
                            content_delta = getattr(delta, "content", None) if delta is not None else None
                            if (reasoning_delta or content_delta or tc_buf) and first_out:
                                timing["llm_first_token_ms"] = round((time.perf_counter() - t_llm) * 1000)
                                first_out = False
                            if not content_delta:
                                continue
                            # While native tool_calls are streaming, ignore content noise.
                            if tc_buf:
                                continue
                            full_text += content_delta
                            if _hold_markup(full_text):
                                continue
                            if not show_thinking:
                                yield _sse({"type": "token", "content": content_delta})
                                continue
                            combined = think_buffer + content_delta
                            think_buffer = ""
                            i = 0
                            while i < len(combined):
                                if not in_think_tag:
                                    opened = _next_think_open(combined, i)
                                    if opened is None:
                                        yield _sse({"type": "token", "content": combined[i:]})
                                        break
                                    tag_start, tag_len = opened
                                    if tag_start > i:
                                        yield _sse({"type": "token", "content": combined[i:tag_start]})
                                    i = tag_start + tag_len
                                    in_think_tag = True
                                else:
                                    closed = _next_think_close(combined, i)
                                    if closed is None:
                                        think_buffer = combined[i:]
                                        break
                                    tag_end, close_len = closed
                                    piece = combined[i:tag_end]
                                    reasoning_text += piece
                                    if reply_trace and reply_trace[-1].get("type") == "thinking":
                                        reply_trace[-1]["content"] = (
                                            str(reply_trace[-1].get("content") or "") + piece
                                        )
                                    else:
                                        reply_trace.append({"type": "thinking", "content": piece})
                                    yield _sse({"type": "reasoning", "content": piece})
                                    i = tag_end + close_len
                                    in_think_tag = False

                    stream = await self._llm_create(
                        {**stream_kwargs, "stream_options": {"include_usage": True}},
                        show_thinking=show_thinking,
                    )
                    async for ev in _pump_stream(stream):
                        yield ev

                    calls: list[dict] = []
                    if tc_buf:
                        for idx in sorted(tc_buf.keys()):
                            slot = tc_buf[idx]
                            name = (slot.get("name") or "").strip()
                            if not name:
                                continue
                            args = parse_tool_args(slot.get("arguments") or "")
                            calls.append({
                                "id": (slot.get("id") or "").strip() or f"stream_{uuid.uuid4().hex[:8]}_{idx}",
                                "name": name,
                                "arguments": args,
                            })
                    elif looks_like_tool_markup(full_text) and parse_tool_markup(full_text):
                        parsed = parse_tool_markup(full_text)
                        leftover = strip_tool_markup(full_text)
                        names = [str(p.get("name") or "") for p in parsed if p.get("name")]
                        logger.info(
                            "stream tool markup awaiting confirm conv=%s tools=%s",
                            conv_id, names,
                        )
                        confirm_id = uuid.uuid4().hex[:12]
                        pending_markup = {
                            "confirm_id": confirm_id,
                            "conv_id": conv_id,
                            "created": time.time(),
                            "body_text": full_text,
                            "leftover": leftover,
                            "calls": [
                                {
                                    "id": f"markup_{uuid.uuid4().hex[:8]}_{i}",
                                    "name": p["name"],
                                    "arguments": dict(p.get("arguments") or {}),
                                }
                                for i, p in enumerate(parsed)
                            ],
                            "messages": list(messages),
                            "params": dict(params),
                            "show_thinking": show_thinking,
                            "reply_trace": list(reply_trace),
                            "tool_actions": list(tool_actions),
                            "reasoning_text": reasoning_text,
                            "mem_refs": list(mem_refs or []),
                            "timing": dict(timing),
                            "token_usage": dict(token_usage),
                            "ctx_usage": dict(ctx_usage),
                        }
                        # Show prose only while waiting; raw body kept for 「否」.
                        full_text = leftover.strip()
                        break

                    if not calls:
                        break

                    messages.append({
                        "role": "assistant",
                        "content": full_text.strip() or None,
                        "tool_calls": [
                            {
                                "id": c["id"],
                                "type": "function",
                                "function": {
                                    "name": c["name"],
                                    "arguments": json.dumps(c["arguments"], ensure_ascii=False),
                                },
                            }
                            for c in calls
                        ],
                    })
                    async for ev in _run_calls(calls):
                        yield ev
                    full_text = ""
                else:
                    # Hit answer-phase tool round cap
                    yield _sse({
                        "type": "warn",
                        "message": "本轮工具调用较多，已根据已有结果作答；需要可再发一句继续。",
                    })

                timing["llm_ms"] = round((time.perf_counter() - t_llm) * 1000)
                if first_out:
                    timing["llm_first_token_ms"] = timing["llm_ms"]
                if finish_reason == "length":
                    cap = params.get("max_tokens")
                    hint = (
                        f"回复因输出上限被截断（max_tokens={cap}）。可在模式调整里改为不限制。"
                        if cap
                        else "回复被模型自身输出上限截断（Ember 未设置 max_tokens）。"
                    )
                    yield _sse({"type": "warn", "message": hint})

                if not pending_markup and looks_like_tool_markup(full_text):
                    parsed = parse_tool_markup(full_text)
                    if parsed:
                        leftover = strip_tool_markup(full_text)
                        confirm_id = uuid.uuid4().hex[:12]
                        pending_markup = {
                            "confirm_id": confirm_id,
                            "conv_id": conv_id,
                            "created": time.time(),
                            "body_text": full_text,
                            "leftover": leftover,
                            "calls": [
                                {
                                    "id": f"markup_{uuid.uuid4().hex[:8]}_{i}",
                                    "name": p["name"],
                                    "arguments": dict(p.get("arguments") or {}),
                                }
                                for i, p in enumerate(parsed)
                            ],
                            "messages": list(messages),
                            "params": dict(params),
                            "show_thinking": show_thinking,
                            "reply_trace": list(reply_trace),
                            "tool_actions": list(tool_actions),
                            "reasoning_text": reasoning_text,
                            "mem_refs": list(mem_refs or []),
                            "timing": dict(timing),
                            "token_usage": dict(token_usage),
                            "ctx_usage": dict(ctx_usage),
                        }
                        full_text = leftover.strip()
                    else:
                        full_text = strip_tool_markup(full_text)
            thinking, saved = _resolve_thinking_and_content(
                full_text,
                reasoning_text,
                show_thinking=show_thinking,
            )
            if pending_markup and not (saved or "").strip():
                saved = ""
            if not token_usage.get("total_tokens"):
                from utils import count_tokens_approx
                prompt_est = count_tokens_approx(
                    "\n".join(str(m.get("content") or "") for m in messages if isinstance(m, dict))
                )
                comp_est = count_tokens_approx(saved or full_text or "")
                token_usage = {
                    "prompt_tokens": prompt_est,
                    "completion_tokens": comp_est,
                    "total_tokens": prompt_est + comp_est,
                }
            timing["prompt_tokens"] = token_usage.get("prompt_tokens") or 0
            timing["completion_tokens"] = token_usage.get("completion_tokens") or 0
            timing["total_tokens"] = token_usage.get("total_tokens") or 0
            timing["context_tokens"] = int(ctx_usage.get("used") or 0)
            timing["context_limit"] = int(ctx_usage.get("limit") or 0)
            t_persist = time.perf_counter()
            msg = await self.store.append_message(
                conv_id,
                "assistant",
                saved,
                thinking=thinking or None,
                memory_refs=mem_refs or None,
                tool_actions=tool_actions or None,
                timing=timing or None,
                trace=reply_trace or None,
            )
            if pending_markup and msg:
                _purge_pending_tool_markup()
                pending_markup["message_id"] = msg.get("id")
                confirm_id = str(pending_markup["confirm_id"])
                _PENDING_TOOL_MARKUP[confirm_id] = pending_markup
                tools_preview = []
                for c in pending_markup.get("calls") or []:
                    args = c.get("arguments") if isinstance(c.get("arguments"), dict) else {}
                    arg_bits = ", ".join(
                        f"{k}={json.dumps(v, ensure_ascii=False)}"
                        for k, v in list(args.items())[:4]
                    )
                    tools_preview.append({
                        "name": c.get("name"),
                        "arguments": args,
                        "summary": f"{c.get('name')}({arg_bits})" if arg_bits else str(c.get("name") or ""),
                    })
                yield _sse({
                    "type": "tool_markup_confirm",
                    "confirm_id": confirm_id,
                    "message_id": msg.get("id"),
                    "tools": tools_preview,
                    "body_text": pending_markup.get("body_text") or "",
                    "leftover": pending_markup.get("leftover") or "",
                })
            t_live = time.perf_counter()
            new_card_id = None
            from live_chain import LiveChainStore, live_chain_enabled

            if live_chain_enabled(self.config):
                lc = LiveChainStore(self.config)
                from memory_scope import conversation_project_id, scope_group_ids_from_conv

                scope = scope_group_ids_from_conv(conv) or set()
                live_gid = sorted(scope)[0] if scope else None
                live_pid = conversation_project_id(conv)
                chain_id = lc.ensure_chain(
                    conv_id,
                    title=(conv.get("title") or "")[:40],
                    memory_group_id=live_gid,
                    project_id=live_pid,
                )
                await self.store.update_live_chain_id(conv_id, chain_id)
                turn_index = lc.append_turn(
                    conv_id,
                    content,
                    saved,
                    user_msg_id=(user_msg or {}).get("id"),
                    assistant_msg_id=(msg or {}).get("id"),
                )
                # ── Live card bridge: auto-slice to card_store on semantic boundaries ──
                try:
                    from live_card_bridge import LiveCardBridge
                    bridge = LiveCardBridge(
                        self.config,
                        ember_embedding=self.ember_embedding,
                    )
                    new_card_id = await bridge.check_and_slice(
                        conv_id, chain_id,
                        turn_text=f"[user] {content}\n[assistant] {saved}",
                        turn_index=turn_index,
                        memory_group_id=live_gid,
                        project_id=live_pid,
                        user_text=content,
                    )
                except Exception as e:
                    logger.debug(f"live_card_bridge check failed: {e}")
            timing["live_ms"] = round((time.perf_counter() - t_live) * 1000)
            timing["persist_ms"] = round((time.perf_counter() - t_persist) * 1000)
            timing["total_ms"] = round((time.perf_counter() - t_start) * 1000)
            if msg:
                msg["timing"] = timing
            logger.info(
                "chat timing conv=%s memory=%dms tools=%dms llm_ttft=%dms llm=%dms live=%dms persist=%dms total=%dms tools_n=%d",
                conv_id,
                timing.get("memory_ms", 0),
                timing.get("tools_ms", 0),
                timing.get("llm_first_token_ms", 0),
                timing.get("llm_ms", 0),
                timing.get("live_ms", 0),
                timing.get("persist_ms", 0),
                timing.get("total_ms", 0),
                len(tool_actions),
            )
            yield _sse({
                "type": "done",
                "message_id": msg.get("id") if msg else None,
                "thinking": thinking or None,
                "content": saved,
                "tool_actions": tool_actions or None,
                "trace": reply_trace or None,
                "live_card_id": new_card_id or None,
                "timing": timing,
                "usage": {
                    "prompt_tokens": timing.get("prompt_tokens") or 0,
                    "completion_tokens": timing.get("completion_tokens") or 0,
                    "total_tokens": timing.get("total_tokens") or 0,
                },
                "context": ctx_usage,
                "model": self.model,
                "tool_markup_confirm_id": (pending_markup or {}).get("confirm_id"),
            })
        except Exception as e:
            logger.exception("chat stream failed")
            yield _sse({"type": "error", "error": str(e)[:500]})

    async def resolve_tool_markup_confirm(
        self,
        conv_id: str,
        confirm_id: str,
        *,
        accept: bool,
    ) -> dict[str, Any]:
        """User chose whether dumped tool markup should run as tools or stay as body text."""
        _purge_pending_tool_markup()
        pending = _PENDING_TOOL_MARKUP.pop(str(confirm_id or "").strip(), None)
        if not pending or pending.get("conv_id") != conv_id:
            raise ValueError("确认已过期或不存在，请重新发送消息")

        message_id = str(pending.get("message_id") or "")
        body_text = str(pending.get("body_text") or "")
        leftover = str(pending.get("leftover") or "")

        if not accept:
            # Keep markup as normal assistant body text.
            updated = await self.store.update_message(
                conv_id,
                message_id,
                content=body_text,
                clear_pending_tool_markup=True,
            )
            return {
                "accepted": False,
                "message_id": message_id,
                "content": body_text,
                "message": updated,
            }

        from memory_scope import conversation_mode, conversation_project_id
        from file_workspace import (
            FILE_TOOL_NAMES, FileWorkspace, FileWorkspaceError, parse_tool_args,
        )
        from reindex import REINDEX_TOOL_NAMES, execute_reindex
        from agent_experiment import EXPERIMENT_TOOL_NAMES, execute_experiment_tool

        conv = await self.store.get(conv_id) or {}
        pid = conversation_project_id(conv)
        mode = conversation_mode(conv)
        project_ready = mode == "project" and bool(pid)
        messages = list(pending.get("messages") or [])
        calls = list(pending.get("calls") or [])
        tool_actions = list(pending.get("tool_actions") or [])
        reply_trace = list(pending.get("reply_trace") or [])
        show_thinking = bool(pending.get("show_thinking"))
        params = dict(pending.get("params") or {})

        async def _dispatch_project_tool(name: str, tool_args: dict) -> str:
            if name in FILE_TOOL_NAMES:
                return FileWorkspace(pid, self.config).execute(name, tool_args)
            if name in REINDEX_TOOL_NAMES:
                ms = self.memory_service
                return await execute_reindex(
                    name,
                    tool_args,
                    card_store=getattr(ms, "card_store", None),
                    ember_embedding=self.ember_embedding,
                    bucket_mgr=self.bucket_mgr,
                    embedding_engine=self.embedding_engine,
                )
            if name in EXPERIMENT_TOOL_NAMES:
                ws = FileWorkspace(pid, self.config)

                async def _inner(step_name: str, step_args: dict) -> str:
                    return await _dispatch_project_tool(step_name, step_args)

                return await execute_experiment_tool(
                    name, tool_args, workspace=ws, execute_tool=_inner,
                )
            mem_args = dict(tool_args)
            mem_args["project_id"] = pid or ""
            mem_args["_isolate_projects"] = True
            return await self.memory_service.execute_tool(name, mem_args)

        messages.append({
            "role": "assistant",
            "content": leftover.strip() or None,
            "tool_calls": [
                {
                    "id": c["id"],
                    "type": "function",
                    "function": {
                        "name": c["name"],
                        "arguments": json.dumps(c.get("arguments") or {}, ensure_ascii=False),
                    },
                }
                for c in calls
            ],
        })

        for c in calls:
            name = str(c.get("name") or "")
            args = c.get("arguments") if isinstance(c.get("arguments"), dict) else {}
            if not isinstance(args, dict):
                args = parse_tool_args(args)
            project_tool = (
                name in FILE_TOOL_NAMES
                or name in REINDEX_TOOL_NAMES
                or name in EXPERIMENT_TOOL_NAMES
            )
            try:
                if project_tool and not project_ready:
                    result = "该工具仅在已绑定项目的项目模式下可用。"
                elif project_tool:
                    result = await _dispatch_project_tool(name, args)
                elif self.memory_service:
                    tool_args = dict(args)
                    tool_args["project_id"] = pid or ""
                    tool_args["_isolate_projects"] = True
                    result = await self.memory_service.execute_tool(name, tool_args)
                else:
                    result = "记忆工具不可用"
            except FileWorkspaceError as e:
                result = f"文件工具失败: {e}"
            except Exception as e:
                logger.warning("confirm tool exec failed name=%s: %s", name, e)
                result = f"工具执行失败: {e}"
            preview = result[:500]
            tool_actions.append({"name": name, "result": preview})
            reply_trace.append({
                "type": "tool",
                "name": name,
                "result": preview,
                "status": "done",
            })
            messages.append({
                "role": "tool",
                "tool_call_id": c["id"],
                "content": result,
            })

        # One follow-up completion with tools still available for chaining, but prefer answer.
        tools = list(CHAT_TOOLS)
        if project_ready and self.memory_service:
            from file_workspace import FILE_TOOLS
            from reindex import REINDEX_TOOLS
            from agent_experiment import EXPERIMENT_TOOLS
            tools = tools + FILE_TOOLS + REINDEX_TOOLS + EXPERIMENT_TOOLS

        follow_kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": params.get("temperature", 0.7),
            "tools": tools,
            "tool_choice": "auto",
        }
        if params.get("max_tokens"):
            follow_kwargs["max_tokens"] = params["max_tokens"]
        comp = await self._llm_create(follow_kwargs, show_thinking=show_thinking)
        choice = comp.choices[0].message
        final_text = str(getattr(choice, "content", None) or "").strip()
        # If model asks for more native tools, execute one more round max.
        if getattr(choice, "tool_calls", None):
            messages.append(choice.model_dump(exclude_none=True))
            for tc in choice.tool_calls:
                fn = tc.function
                name = fn.name
                args = parse_tool_args(fn.arguments or "{}")
                try:
                    if name in FILE_TOOL_NAMES or name in REINDEX_TOOL_NAMES or name in EXPERIMENT_TOOL_NAMES:
                        if not project_ready:
                            result = "该工具仅在已绑定项目的项目模式下可用。"
                        else:
                            result = await _dispatch_project_tool(name, args)
                    elif self.memory_service:
                        tool_args = dict(args)
                        tool_args["project_id"] = pid or ""
                        tool_args["_isolate_projects"] = True
                        result = await self.memory_service.execute_tool(name, tool_args)
                    else:
                        result = "记忆工具不可用"
                except Exception as e:
                    result = f"工具执行失败: {e}"
                preview = result[:500]
                tool_actions.append({"name": name, "result": preview})
                reply_trace.append({
                    "type": "tool", "name": name, "result": preview, "status": "done",
                })
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })
            follow_kwargs["messages"] = messages
            follow_kwargs.pop("tools", None)
            follow_kwargs.pop("tool_choice", None)
            comp2 = await self._llm_create(follow_kwargs, show_thinking=show_thinking)
            final_text = str(getattr(comp2.choices[0].message, "content", None) or "").strip()

        from tool_markup import looks_like_tool_markup, strip_tool_markup
        if looks_like_tool_markup(final_text):
            final_text = strip_tool_markup(final_text)
        if not final_text:
            final_text = leftover.strip() or "工具已执行完成。"

        updated = await self.store.update_message(
            conv_id,
            message_id,
            content=final_text,
            tool_actions=tool_actions or None,
            trace=reply_trace or None,
            clear_pending_tool_markup=True,
        )
        return {
            "accepted": True,
            "message_id": message_id,
            "content": final_text,
            "tool_actions": tool_actions,
            "trace": reply_trace,
            "message": updated,
        }


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
