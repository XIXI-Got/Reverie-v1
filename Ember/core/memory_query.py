# ============================================================
# Module: Active memory query (memory_query.py)
# User-initiated scan: /query, 查一下 — does not alter auto-surfacing.
# Card-track only (legacy bucket scan retired in cleanup A5).
# ============================================================

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger("ember.memory_query")

QUERY_CMD_RE = re.compile(r"^/query\s+(.+)$", re.I)
NL_QUERY_RE = re.compile(r"^查一下\s*(.+)$")


def parse_active_query_command(text: str) -> str | None:
    """Detect /query or 查一下 — return keyword or None."""
    raw = (text or "").strip()
    if not raw:
        return None
    m = QUERY_CMD_RE.match(raw)
    if m:
        return (m.group(1) or "").strip() or None
    m = NL_QUERY_RE.match(raw)
    if m:
        return (m.group(1) or "").strip() or None
    return None


async def active_memory_query(
    keyword: str,
    config: dict,
    *,
    ember_embedding: Any = None,
    limit: int = 30,
) -> list[dict]:
    """Explicit card search for the chat /query command.

    Delegates to ``card_surfacing.search_cards_hybrid`` (text + optional
    vector); returns hit dicts with id/title/summary/chain_id/timestamp/score.
    """
    kw = (keyword or "").strip()
    if not kw:
        return []
    from card_surfacing import search_cards_hybrid

    hits = await search_cards_hybrid(
        kw, config, ember_embedding=ember_embedding, limit=max(1, int(limit)),
    )
    return list(hits or [])


def format_query_results(keyword: str, results: list[dict], *, match_mode: str = "cards") -> str:
    """Human-readable list for chat /query response."""
    if not results:
        return f"未找到与「{keyword}」相关的记忆（模式：{match_mode}）。"

    lines = [f"记忆查询「{keyword}」共 {len(results)} 条（{match_mode}）：", ""]
    for i, r in enumerate(results, start=1):
        chain = r.get("chain_id") or "—"
        ts = r.get("timestamp") or "—"
        title = r.get("title") or r.get("id", "")
        summary = (r.get("summary") or "").replace("\n", " ").strip()
        if len(summary) > 600:
            summary = summary[:600] + "…"
        lines.append(f"{i}. {title}")
        lines.append(f"   时间: {ts} · 链: {chain} · 分数: {float(r.get('score') or 0):.2f}")
        if summary:
            lines.append(f"   摘要: {summary}")
        lines.append("")
    return "\n".join(lines).strip()
