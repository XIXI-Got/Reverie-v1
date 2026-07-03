# ============================================================
# Module: Tool Formatters (tool_formatters.py)
# MCP / Chat text formatting from structured breath_data dicts.
# ============================================================

from __future__ import annotations


def format_breath_text(data: dict) -> str:
    """Format MCP breath_data dict into the same text server.py breath() produced."""
    mode = data.get("mode", "")

    if mode == "error":
        return data.get("message", "记忆系统暂时无法访问。")

    if mode == "importance_min":
        lines = data.get("lines") or []
        if not lines:
            return data.get("empty_message", "没有可以展示的记忆。")
        return "\n---\n".join(lines)

    if mode == "surfacing":
        pinned = data.get("pinned_lines") or []
        dynamic = data.get("dynamic_lines") or []
        if not pinned and not dynamic:
            return data.get("empty_message", "权重池平静，没有需要处理的记忆。")
        parts = []
        if pinned:
            parts.append("=== 核心准则 ===\n" + "\n---\n".join(pinned))
        if dynamic:
            parts.append("=== 浮现记忆 ===\n" + "\n---\n".join(dynamic))
        return "\n\n".join(parts)

    if mode == "feel":
        if data.get("error_message"):
            return data["error_message"]
        entries = data.get("entries") or []
        if not entries:
            return data.get("empty_message", "没有留下过 feel。")
        return "=== 你留下的 feel ===\n" + "\n---\n".join(entries)

    if mode == "query":
        lines = data.get("lines") or []
        if not lines:
            return data.get("empty_message", "未找到相关记忆。")
        return "\n---\n".join(lines)

    if mode == "chat_query":
        lines = data.get("lines") or []
        return "\n".join(lines) if lines else data.get(
            "empty_message", "未找到与当前话题足够相关的记忆。"
        )

    if mode == "chat_surfacing":
        lines = data.get("lines") or []
        return "\n".join(lines) if lines else data.get(
            "empty_message", "近期没有需要浮现的记忆。"
        )

    return data.get("message", "未知 breath 模式。")


def format_breath_chat_text(data: dict) -> str:
    """Alias for chat modes; same output as format_breath_text for chat_* modes."""
    return format_breath_text(data)
