# ============================================================
# Module: Tool Formatters (tool_formatters.py)
# MCP / Chat text formatting from structured *_data dicts.
# ============================================================

from __future__ import annotations

from subjective_time import VALID_MODES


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
            return data.get("empty_message", "卡片池平静，没有需要浮现的记忆。")
        parts = []
        if pinned:
            parts.append("=== 核心准则 ===\n" + "\n---\n".join(pinned))
        if dynamic:
            parts.append("=== 浮现记忆 ===\n" + "\n---\n".join(dynamic))
        return "\n\n".join(parts)

    if mode == "project_replay":
        dynamic = data.get("dynamic_lines") or []
        if not dynamic:
            return data.get("empty_message", "项目暂无记忆。")
        return "=== 项目记忆回放 ===\n" + "\n---\n".join(dynamic)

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

    if mode == "chat_project_replay":
        lines = data.get("lines") or []
        return "\n".join(lines) if lines else data.get(
            "empty_message", "项目暂无记忆。"
        )

    return data.get("message", "未知 breath 模式。")


def format_breath_chat_text(data: dict) -> str:
    """Alias for chat modes; same output as format_breath_text for chat_* modes."""
    return format_breath_text(data)


def _hold_id(data: dict) -> str:
    return str(data.get("card_id") or data.get("bucket_id") or data.get("result_name") or "")


def format_hold_text(data: dict) -> str:
    mode = data.get("mode", "")
    if mode == "error":
        return data.get("message", "内容为空，无法存储。")
    if mode == "digest_cards":
        results = data.get("results") or []
        if not results:
            return "未能拆成有效卡片。"
        lines = [format_hold_text(r) for r in results]
        return f"已写入 {len(results)} 张卡片\n" + "\n".join(lines)
    if mode == "feel":
        return f"🫧feel→{_hold_id(data)}"
    cid = _hold_id(data)
    title = data.get("title") or data.get("name") or ""
    cat = data.get("category") or ",".join(data.get("domain") or [])
    extra = f" {title}".rstrip()
    if cat:
        extra += f" [{cat}]"
    if mode == "pinned":
        return f"📌钉选卡片→{cid}{extra}"
    if mode in ("merge", "create", "card"):
        action = "合并卡片→" if mode == "merge" else "新建卡片→"
        return f"{action}{cid}{extra}"
    return data.get("message", "未知 hold 模式。")


def format_hold_chat_text(data: dict) -> str:
    mode = data.get("mode", "")
    if mode == "error":
        return data.get("message", "内容过短，未存储。")
    if mode == "digest_cards":
        results = [format_hold_chat_text(r) for r in (data.get("results") or [])]
        if not results:
            return "未能拆成有效卡片。"
        return f"已写入 {len(results)} 张卡片:\n" + "\n".join(results)
    cid = _hold_id(data)
    if mode == "chat_feel":
        domain = ",".join(data.get("domain") or [])
        return (
            f"已记录{data.get('label', '感受')} → {data.get('name', '')} "
            f"[{domain}] id={cid}"
        )
    if mode == "chat_memory":
        cat = data.get("category") or ",".join(data.get("domain") or [])
        return (
            f"已记录{data.get('label', '记忆')} → {data.get('name') or data.get('title') or ''} "
            f"[{cat}] card_id={cid}"
        )
    return format_hold_text(data)


def format_grow_text(data: dict) -> str:
    mode = data.get("mode", "")
    if mode == "error":
        return data.get("message", "内容为空或整理失败。")
    if mode in ("digest_cards", "create", "pinned", "merge", "card"):
        return format_hold_text(data)
    if mode == "short":
        action = "合并" if data.get("merged") else "新建"
        a = data.get("analysis") or {}
        return (
            f"{action} → {data.get('result_name', '')} | "
            f"{','.join(a.get('domain', []))} "
            f"V{a.get('valence', 0.5):.1f}/A{a.get('arousal', 0.3):.1f}"
        )
    if mode == "digest":
        lines = []
        for r in data.get("results") or []:
            if r.get("kind") == "merged":
                lines.append(f"📎{r.get('name', '')}")
            elif r.get("kind") == "created":
                lines.append(f"📝{r.get('name', '')}")
            else:
                lines.append(f"⚠️{r.get('name', '?')}")
        total = data.get("total", 0)
        return (
            f"{total}条|新{data.get('created', 0)}合{data.get('merged', 0)}\n"
            + "\n".join(lines)
        )
    return format_hold_text(data)


def format_grow_chat_text(data: dict) -> str:
    mode = data.get("mode", "")
    if mode == "error":
        return data.get("message", "内容为空。")
    if mode in ("chat_short", "chat_fallback"):
        return format_hold_chat_text(data.get("hold") or {})
    if mode in ("chat_digest", "digest_cards", "chat_memory", "create", "pinned"):
        return format_hold_chat_text(data)
    return format_grow_text(data)


def format_trace_text(data: dict) -> str:
    mode = data.get("mode", "")
    if mode == "forbidden":
        return data.get("message", "记忆已锁定，无法修改或删除。")
    if mode == "error":
        return data.get("message", "修改失败。")
    if mode == "noop":
        return data.get("message", "没有任何字段需要修改。")
    if mode == "paused":
        return data.get("message", "trace 已暂停。")
    if mode == "not_found":
        return f"未找到卡片: {data.get('card_id') or data.get('bucket_id', '')}"
    if mode == "deleted":
        return f"已删除卡片: {data.get('card_id') or data.get('bucket_id', '')}"
    if mode == "updated":
        bucket_id = data.get("card_id") or data.get("bucket_id", "")
        updates = data.get("updates") or {}
        changed = ", ".join(f"{k}={v}" for k, v in updates.items() if k != "content")
        if "content" in updates:
            changed += (", content=已替换" if changed else "content=已替换")
        if "resolved" in updates:
            changed += (
                " → 已沉底，只在关键词触发时重新浮现"
                if updates["resolved"]
                else " → 已重新激活，将参与浮现排序"
            )
        if "digested" in updates:
            changed += (
                " → 已隐藏，保留但不再浮现"
                if updates["digested"]
                else " → 已取消隐藏，重新参与浮现"
            )
        return f"已修改卡片 {bucket_id}: {changed}"
    return data.get("message", "未知 trace 模式。")


def format_trace_chat_text(data: dict) -> str:
    mode = data.get("mode", "")
    if mode == "forbidden":
        return data.get("message", "记忆已锁定，无法修改或删除。")
    if mode == "error":
        return data.get("message", "修改失败。")
    if mode == "noop":
        return data.get("message", "没有需要修改的字段。")
    if mode == "not_found":
        return f"未找到 {data.get('bucket_id', '')}"
    if mode == "deleted":
        return f"已删除 {data.get('bucket_id', '')}"
    if mode == "updated":
        fields = data.get("fields") or []
        return f"已更新 {data.get('bucket_id', '')}: {', '.join(fields)}"
    return format_trace_text(data)


def format_pulse_text(data: dict) -> str:
    mode = data.get("mode", "")
    if mode == "error":
        return data.get("message", "获取系统状态失败。")
    status = data.get("status") or {}
    header = (
        f"=== Reverie 记忆系统 ===\n"
        f"固化记忆桶: {status.get('permanent_count', 0)} 个\n"
        f"动态记忆桶: {status.get('dynamic_count', 0)} 个\n"
        f"归档记忆桶: {status.get('archive_count', 0)} 个\n"
        f"总存储大小: {status.get('total_size_kb', 0):.1f} KB\n"
        f"衰减引擎: {'运行中' if status.get('decay_running') else '已停止'}\n"
    )
    if mode == "partial":
        return header + f"\n列出记忆桶失败: {data.get('list_error', '')}"
    if data.get("empty"):
        return header + "\n记忆库为空。"
    lines = []
    for row in data.get("lines") or []:
        resolved_tag = " [已解决]" if row.get("resolved") else ""
        domains = ",".join(row.get("domains") or [])
        val = row.get("valence", 0.5)
        aro = row.get("arousal", 0.3)
        tags = ",".join(row.get("tags") or [])
        lines.append(
            f"{row.get('icon', '💭')} [{row.get('name', '')}]{resolved_tag} "
            f"bucket_id:{row.get('bucket_id', '')} "
            f"主题:{domains} "
            f"情感:V{val:.1f}/A{aro:.1f} "
            f"重要:{row.get('importance', '?')} "
            f"权重:{row.get('score', 0):.2f} "
            f"标签:{tags}"
        )
    return header + "\n=== 记忆列表 ===\n" + "\n".join(lines)


def format_recall_text(data: dict) -> str:
    mode = data.get("mode", "")
    if mode == "error":
        return data.get("message", "记忆系统暂时无法访问。")
    if mode == "empty":
        return data.get("message", "没有需要消化的新记忆。")
    header = (
        "=== Dreaming ===\n"
        "以下是你最近的记忆。用第一人称想：\n"
        "- 这些东西里有什么在你这里留下了重量？\n"
        "- 有什么还没想清楚？\n"
        "- 有什么可以放下了？\n"
        "想完之后：值得放下的用 trace(bucket_id, resolved=1)；\n"
        "有沉淀的用 hold(content=\"...\", feel=True, source_bucket=\"bucket_id\", valence=你的感受) 写下来。\n"
        "valence 是你对这段记忆的感受，不是事件本身的情绪。\n"
        "没有沉淀就不写，不强迫产出。\n"
    )
    parts = []
    for p in data.get("parts") or []:
        resolved_tag = " [已解决]" if p.get("resolved") else " [未解决]"
        domains = ",".join(p.get("domains") or [])
        parts.append(
            f"[{p.get('name', '')}]{resolved_tag} "
            f"主题:{domains} V{p.get('valence', 0.5):.1f}/A{p.get('arousal', 0.3):.1f} "
            f"创建:{p.get('created', '')}\n"
            f"ID: {p.get('bucket_id', '')}\n"
            f"{p.get('content_preview', '')}"
        )
    return (
        header + "\n---\n".join(parts)
        + (data.get("connection_hint") or "")
        + (data.get("crystal_hint") or "")
    )


def format_context_peek_text(data: dict) -> str:
    if data.get("mode") != "ok":
        return ""
    ws = data.get("window_size", 5)
    turns = data.get("turn_count", 0)
    buf_lines = data.get("buffer_lines") or []
    buf_part = (
        "\n".join(buf_lines)
        if buf_lines
        else "(缓冲区为空，尚未积累足够对话轮次)"
    )
    la = data.get("last_auto_retrieval")
    if la:
        auto_part = (
            f"触发轮次: 第 {la.get('turn')} 轮\n"
            f"触发时 query 片段: {la.get('query_snippet', '')}\n"
            f"内部 breath 检索摘要:\n{la.get('result', '(无结果)')}"
        )
    else:
        auto_part = "尚无自动唤起记录（需积累至少 trigger_every 轮对话内容后首次触发）"
    return (
        f"=== Phase 3 对话上下文 Buffer (window={ws}, 当前积累 {turns} 轮) ===\n"
        f"{buf_part}\n\n"
        f"=== 最近一次自动唤起 (in-RAM) ===\n{auto_part}\n\n"
        f"提示: 本结果仅供参考。若高度相关，可自然融入对话；否则请忽略。"
    )


def format_wander_text(data: dict) -> str:
    mode = data.get("mode", "")
    if mode in ("disabled", "error", "no_seeds"):
        return data.get("message", "")
    if mode == "no_hits":
        return (
            f"Sampled {data.get('seed_count', 0)} wander seeds "
            f"({data.get('seed_preview', '')}...), but no results met similarity threshold."
        )
    if mode == "filtered_empty":
        seeds = data.get("seed_ids") or []
        preview = ",".join(seeds[:2])
        return f"Wander seeds ready but no results after filter (seeds: {preview}...)."
    hits = data.get("hits") or []
    hdr = (
        f"=== Vector Wander (seeds={len(data.get('seed_ids') or [])}, "
        f"strategy={data.get('strategy', 'random')}, multi_hop={data.get('multi_hop', False)}, "
        f"noise={'on' if data.get('force_noise') else 'cfg'}) ===\n"
    )
    return hdr + "\n---\n".join(h["line"] for h in hits)


def format_spread_text(data: dict) -> str:
    mode = data.get("mode", "")
    if mode == "error":
        return data.get("message", "")
    if mode == "empty":
        return data.get("message", "")
    lines = [
        f"=== Spreading Activation ({data.get('count', 0)} nodes, "
        f"max_hops={data.get('max_hops', 0)}, "
        f"decay={data.get('effective_decay', 0):.2f}) ===",
    ]
    for node in data.get("nodes") or []:
        role = "seed" if node.get("is_seed") else "linked"
        lines.append(
            f"[act:{node.get('activation', 0):.3f}|hops:{node.get('hops', 0)}|{role}] "
            f"{node.get('title', '')} (via {node.get('paths_str', 'seed')})"
        )
    return "\n".join(lines)


def format_sleep_text(data: dict) -> str:
    return data.get("text", "")


def format_tick_text(data: dict) -> str:
    if data.get("mode") == "error":
        return data.get("message", "tick failed")
    state = data.get("state") or {}
    return (
        f"tick={state.get('tick', 0)} mode={state.get('mode', '')} "
        f"subjective_days≈{state.get('subjective_days', 0)}"
    )


def format_session_mode_text(data: dict) -> str:
    if data.get("mode") == "error":
        return data.get("message", "session_mode failed")
    state = data.get("state") or {}
    valid = ", ".join(data.get("valid_modes") or list(VALID_MODES))
    return (
        f"mode={state.get('mode', '')} tick={state.get('tick', 0)} "
        f"subjective_days≈{state.get('subjective_days', 0)} "
        f"(valid: {valid})"
    )
