# Card / bucket vector reindex tools for project-mode chat.
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("ember.reindex")

REINDEX_TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "reindex_card",
            "description": (
                "根据卡片当前 JSON 重算单条向量并写入 embedding 库。"
                "修改卡片正文后必须调用，检索才会命中新内容。"
                "失败时保留原向量。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string", "description": "卡片 id，如 card_ab12cd"},
                },
                "required": ["card_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reindex_bucket",
            "description": (
                "重算一个记忆桶的向量，并重算 source_bucket/bucket_id 指向该桶的卡片。"
                "用于桶正文已改但排队重算未跟上的情况。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "bucket_id": {"type": "string", "description": "桶 id"},
                },
                "required": ["bucket_id"],
            },
        },
    },
]

REINDEX_TOOL_NAMES = frozenset(t["function"]["name"] for t in REINDEX_TOOLS)


def card_embed_text(card: dict | None) -> str:
    """Build embedding text from the live card JSON, including body."""
    if not isinstance(card, dict):
        return ""
    title = str(card.get("title") or "").strip()
    summary = str(card.get("summary") or "").strip()
    body = str(card.get("excerpt") or card.get("content") or "").strip()
    labels = ", ".join(
        str(x).strip() for x in (card.get("topic_labels") or []) if str(x).strip()
    )
    return "\n".join(part for part in (title, summary, body, labels) if part)


def _embed_unavailable(store: Any, *, kind: str) -> str | None:
    if store is None:
        return f"重算失败: {kind} embedding 服务不可用，已保留原向量"
    if not getattr(store, "enabled", False):
        return f"重算失败: {kind} embedding 服务不可用，已保留原向量"
    return None


async def reindex_card(
    card_id: str,
    *,
    card_store: Any,
    ember_embedding: Any,
) -> str:
    cid = str(card_id or "").strip()
    if not cid:
        return "重算失败: 缺少 card_id"
    if card_store is None:
        return "重算失败: CardStore 不可用"
    card = card_store.get(cid)
    if not card:
        return f"重算失败: 卡片不存在（{cid}）"
    err = _embed_unavailable(ember_embedding, kind="card")
    if err:
        return err
    text = card_embed_text(card)
    if not text.strip():
        return f"重算失败: 卡片 {cid} 无正文可嵌入，已保留原向量"
    summary = str(card.get("summary") or "").strip()
    try:
        n = await ember_embedding.store_card_vectors(cid, text, summary)
    except Exception as e:
        logger.warning("reindex_card failed for %s: %s", cid, e)
        return f"重算失败: embedding 服务不可用（{e}），已保留原向量"
    if n <= 0:
        return "重算失败: embedding 服务不可用或生成失败，已保留原向量"
    return f"已重算卡片向量: {cid}（{len(text)} chars，{n} 个向量）"


def _card_belongs_to_bucket(card: dict, bucket_id: str) -> bool:
    bid = str(bucket_id or "").strip()
    if not bid:
        return False
    for key in ("source_bucket", "bucket_id", "source_bucket_id"):
        if str(card.get(key) or "").strip() == bid:
            return True
    return False


async def reindex_bucket(
    bucket_id: str,
    *,
    bucket_mgr: Any,
    embedding_engine: Any,
    card_store: Any = None,
    ember_embedding: Any = None,
) -> str:
    bid = str(bucket_id or "").strip()
    if not bid:
        return "重算失败: 缺少 bucket_id"
    if bucket_mgr is None:
        return "重算失败: BucketManager 不可用"
    bucket = await bucket_mgr.get(bid)
    if not bucket:
        return f"重算失败: 桶不存在（{bid}）"

    lines: list[str] = []
    err = _embed_unavailable(embedding_engine, kind="bucket")
    if err:
        return err
    content = str(bucket.get("content") or "").strip()
    if not content:
        lines.append(f"桶 {bid} 无正文，跳过桶向量")
    else:
        try:
            ok = await embedding_engine.generate_and_store(bid, content)
        except Exception as e:
            logger.warning("reindex_bucket failed for %s: %s", bid, e)
            return f"重算失败: embedding 服务不可用（{e}），已保留原向量"
        if not ok:
            return "重算失败: embedding 服务不可用或生成失败，已保留原向量"
        lines.append(f"已重算桶向量: {bid}")

    card_ok = card_fail = 0
    if card_store is not None and ember_embedding is not None:
        if _embed_unavailable(ember_embedding, kind="card"):
            lines.append("卡片 embedding 不可用，已跳过关联卡片（桶向量已按上面结果处理）")
        else:
            for card in card_store.list_all():
                if not _card_belongs_to_bucket(card, bid):
                    continue
                cid = str(card.get("id") or "")
                result = await reindex_card(
                    cid, card_store=card_store, ember_embedding=ember_embedding,
                )
                if result.startswith("已重算"):
                    card_ok += 1
                else:
                    card_fail += 1
            lines.append(f"关联卡片: 成功 {card_ok}，失败 {card_fail}")
    return "\n".join(lines) if lines else f"桶 {bid} 无需重算"


async def execute_reindex(
    name: str,
    args: dict | None,
    *,
    card_store: Any,
    ember_embedding: Any,
    bucket_mgr: Any,
    embedding_engine: Any,
) -> str:
    args = args or {}
    if name == "reindex_card":
        return await reindex_card(
            str(args.get("card_id") or ""),
            card_store=card_store,
            ember_embedding=ember_embedding,
        )
    if name == "reindex_bucket":
        return await reindex_bucket(
            str(args.get("bucket_id") or ""),
            bucket_mgr=bucket_mgr,
            embedding_engine=embedding_engine,
            card_store=card_store,
            ember_embedding=ember_embedding,
        )
    return f"未知重算工具: {name}"
