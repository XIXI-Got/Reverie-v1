# ============================================================
# Module: Active memory query (memory_query.py)
# User-initiated scan: /query, 查一下, 探寻页 — does not alter auto-surfacing.
# ============================================================

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

from chain_store import ChainStore
from memory_match import (
    expand_keywords,
    keywords_for_search,
    resolve_match_mode,
    score_text_match,
    text_matches_query,
    build_bigram_df,
    content_bigrams_are_all_absent,
)
from network_graph import load_chain_memory_buckets
from spreading_activation import activate as sa_activate, merge_scores as sa_merge

if TYPE_CHECKING:
    from bucket_manager import BucketManager
    from embedding_engine import EmbeddingEngine

logger = logging.getLogger("reverie.memory_query")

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


def _node_timestamp(chain: dict, node: dict) -> str:
    rnd = node.get("source_round")
    if rnd is not None:
        return f"第{rnd}轮"
    created = chain.get("created") or ""
    idx = node.get("index", "?")
    return f"{created}·节点{idx}" if created else f"节点{idx}"


def _summary(text: str, max_len: int = 160) -> str:
    s = (text or "").replace("\n", " ").strip()
    if len(s) > max_len:
        return s[:max_len] + "…"
    return s


async def active_memory_query(
    keyword: str,
    config: dict,
    bucket_mgr: "BucketManager",
    embedding_engine: "EmbeddingEngine | None" = None,
    *,
    limit: int = 30,
    match_mode: str | None = None,
) -> list[dict]:
    """
    Scan chain nodes + memory cards; return structured hits.
    Fields: id, title, timestamp, chain_id, node_index, summary, score, source
    """
    kw = (keyword or "").strip()
    if not kw:
        return []

    mode = resolve_match_mode(config, match_mode)
    mm = config.get("memory_match", {}) or {}
    kws = expand_keywords(keywords_for_search(kw, mode), config)
    limit = max(1, min(int(limit), 100))

    sem_enabled = bool(mm.get("semantic_associations", True))

    hits: list[dict] = []
    seen_ids: set[str] = set()

    cs = ChainStore(config)
    for chain in cs.list_all():
        cid = chain.get("id", "")
        for node in chain.get("nodes") or []:
            title = node.get("legacy_name") or f"节点{node.get('index', '?')}"
            body = node.get("content") or ""
            searchable = f"{title}\n{body}"
            if not text_matches_query(searchable, kw, mode, extra_keywords=kws):
                continue
            bid = str(node.get("legacy_bucket_id") or f"chain:{cid}:{node.get('index')}")
            if bid in seen_ids:
                continue
            seen_ids.add(bid)
            sc = score_text_match(searchable, kw, mode)
            hits.append({
                "id": bid,
                "title": title,
                "timestamp": _node_timestamp(chain, node),
                "chain_id": cid,
                "node_index": int(node.get("index", 0)),
                "summary": _summary(body),
                "score": round(sc, 4),
                "match_mode": mode,
                "source": "chain",
                "topics": node.get("topics") or [],
            })

    try:
        buckets = await bucket_mgr.list_all(include_archive=False)
        chain_buckets = await load_chain_memory_buckets(bucket_mgr, config)
        seen_bucket = {b["id"] for b in buckets}
        for cb in chain_buckets:
            if cb["id"] not in seen_bucket:
                buckets.append(cb)
    except Exception as e:
        logger.warning(f"active_memory_query bucket load: {e}")
        buckets = []

    bigram_df = build_bigram_df(buckets) if buckets else {}
    anchor_penalty = float(mm.get("content_anchor_penalty", 0.15))
    anchor_enabled = bool(mm.get("content_anchor_enabled", True))

    for b in buckets:
        bid = b.get("id", "")
        if not bid or bid in seen_ids:
            continue
        meta = b.get("metadata", {}) or {}
        title = meta.get("name") or bid
        body = b.get("content") or ""
        searchable = f"{title}\n{body}"
        if not text_matches_query(searchable, kw, mode, extra_keywords=kws):
            continue
        seen_ids.add(bid)
        sc = score_text_match(searchable, kw, mode)
        hits.append({
            "id": bid,
            "title": title,
            "timestamp": meta.get("last_active") or meta.get("created") or "",
            "chain_id": meta.get("chain_id"),
            "node_index": meta.get("node_index"),
            "summary": _summary(body),
            "score": round(sc, 4),
            "match_mode": mode,
            "source": meta.get("type") or "bucket",
            "topics": meta.get("domain") or [],
        })

    if (
        sem_enabled
        and embedding_engine is not None
        and getattr(embedding_engine, "enabled", False)
    ):
        hits = await _semantic_supplement(
            hits, kw, config, bucket_mgr, embedding_engine, mode, limit, seen_ids,
        )

    # ── Content-anchor penalty: suppress trap queries ──
    if anchor_enabled and content_bigrams_are_all_absent(kw, bigram_df):
        for h in hits:
            h["score"] = round(float(h.get("score", 0)) * anchor_penalty, 4)

    hits.sort(
        key=lambda h: (
            -float(h.get("score") or 0),
            h.get("chain_id") or "",
            int(h.get("node_index") or 0),
        ),
    )

    # ── Reverie v2: Spreading Activation ─────────────────
    sa_cfg = config.get("spreading_activation", {}) or {}
    if bool(sa_cfg.get("enabled", False)):
        n_seeds = int(sa_cfg.get("seed_count", 5))
        seed_ids = [
            str(h["id"])
            for h in sorted(hits, key=lambda x: float(x.get("score") or 0), reverse=True)[:n_seeds]
        ]
        try:
            activation_map = await sa_activate(
                seed_ids, config, bucket_mgr, embedding_engine,
            )
            hits = sa_merge(hits, activation_map, config, score_field="score")
        except Exception as e:
            logger.warning(f"Spreading activation failed (fallback to score-sort): {e}")

    return hits[:limit]


async def _semantic_supplement(
    existing: list[dict],
    keyword: str,
    config: dict,
    bucket_mgr: "BucketManager",
    embedding_engine: "EmbeddingEngine",
    mode: str,
    limit: int,
    seen_ids: set[str],
) -> list[dict]:
    """Lightweight embedding fallback when fuzzy text hits are sparse."""
    mm = config.get("memory_match", {}) or {}
    min_cos = float(mm.get("semantic_min_cosine", 0.55))
    try:
        qvec = await embedding_engine._generate_embedding(keyword)
        if not qvec:
            return existing
    except Exception as e:
        logger.debug(f"semantic query embed failed: {e}")
        return existing

    out = list(existing)
    cs = ChainStore(config)
    for chain in cs.list_all():
        cid = chain.get("id", "")
        for node in chain.get("nodes") or []:
            bid = str(node.get("legacy_bucket_id") or f"chain:{cid}:{node.get('index')}")
            if bid in seen_ids:
                continue
            body = (node.get("content") or "")[:800]
            if not body:
                continue
            try:
                nvec = await embedding_engine.get_embedding(bid)
                if not nvec:
                    nvec = await embedding_engine._generate_embedding(body[:400])
                if not nvec:
                    continue
                cos = embedding_engine._cosine_similarity(qvec, nvec)
            except Exception:
                continue
            if cos < min_cos:
                continue
            seen_ids.add(bid)
            title = node.get("legacy_name") or f"节点{node.get('index', '?')}"
            out.append({
                "id": bid,
                "title": title,
                "timestamp": _node_timestamp(chain, node),
                "chain_id": cid,
                "node_index": int(node.get("index", 0)),
                "summary": _summary(body),
                "score": round(cos, 4),
                "match_mode": "semantic",
                "source": "chain",
                "topics": node.get("topics") or [],
            })
            if len(out) >= limit:
                break
        if len(out) >= limit:
            break
    return out


def format_query_results(keyword: str, results: list[dict], *, match_mode: str = "fuzzy") -> str:
    """Human-readable list for chat /query response."""
    if not results:
        return f"未找到与「{keyword}」相关的记忆（模式：{match_mode}）。"

    lines = [f"记忆查询「{keyword}」共 {len(results)} 条（{match_mode}）：", ""]
    for i, r in enumerate(results, start=1):
        chain = r.get("chain_id") or "—"
        ts = r.get("timestamp") or "—"
        title = r.get("title") or r.get("id", "")
        summary = r.get("summary") or ""
        lines.append(f"{i}. {title}")
        lines.append(f"   时间: {ts} · 链: {chain} · 节点: {r.get('node_index') or '—'}")
        if summary:
            lines.append(f"   摘要: {summary}")
        lines.append("")
    return "\n".join(lines).strip()
