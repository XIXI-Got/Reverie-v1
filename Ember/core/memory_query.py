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

logger = logging.getLogger("ember.memory_query")


def _project_meta_fields(meta: dict | None) -> dict:
    m = meta or {}
    return {
        "project_id": m.get("project_id") or "",
    }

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


def _summary(text: str, max_len: int = 600, *, embedding_text: str = "") -> str:
    """Best-effort summary: prefer embedding_text (LLM-refined, entity-dense),
    fall back to plain truncation of content."""
    if embedding_text and embedding_text.strip():
        s = embedding_text.strip().replace("\n", " ")
        if len(s) > max_len:
            return s[:max_len] + "…"
        return s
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
    project_id: str = "",
) -> list[dict]:
    """
    Scan chain nodes + memory cards; return structured hits.
    Fields: id, title, timestamp, chain_id, node_index, summary, score, source
    """
    kw = (keyword or "").strip()
    if not kw:
        return []

    from utils import normalize_project_id

    norm_pid = normalize_project_id(project_id)
    mode = resolve_match_mode(config, match_mode)
    mm = config.get("memory_match", {}) or {}
    kws = expand_keywords(keywords_for_search(kw, mode, config=config), config)
    limit = max(1, min(int(limit), 100))
    # 修复：Phase 1 链节点关键词过滤引用 min_kw_ratio，此前未定义导致 UnboundLocalError
    min_kw_ratio = float(mm.get("min_keyword_ratio", 0.3))

    sem_enabled = bool(mm.get("semantic_associations", True))

    # ── Vector-only mode: skip text_matches_query, pure cosine retrieval ──
    retrieval_cfg = config.get("retrieval", {}) or {}
    vector_only = bool(retrieval_cfg.get("vector_only", False))
    emb_available = embedding_engine is not None and getattr(embedding_engine, "enabled", False)

    if vector_only and emb_available:
        # Pure vector baseline — no text matching at all
        hits = await _vector_search(
            kw, config, bucket_mgr, embedding_engine, limit, seen_ids=set(),
            project_id=norm_pid,
        )
        hits.sort(
            key=lambda h: (
                -float(h.get("score") or 0),
                h.get("chain_id") or "",
                int(h.get("node_index") or 0),
            ),
        )
        # Spreading Activation still applies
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
        # Min score gate for vector-only path too
        ms = float(mm.get("min_score", 0.0))
        if ms > 0:
            hits = [h for h in hits if float(h.get("score", 0)) >= ms]
        return hits[:limit]

    hits: list[dict] = []
    seen_ids: set[str] = set()
    chain_candidates: list[dict] = []

    # Phase 1: collect chain node candidates (without scoring — need DF first)
    if not norm_pid:
        cs = ChainStore(config)
        for chain in cs.list_all():
            cid = chain.get("id", "")
            for node in chain.get("nodes") or []:
                title = node.get("legacy_name") or f"节点{node.get('index', '?')}"
                body = node.get("content") or ""
                searchable = f"{title}\n{body}"
                if not text_matches_query(searchable, kw, mode, extra_keywords=kws, min_keyword_ratio=min_kw_ratio):
                    continue
                # 修复：bid 此前未定义导致 UnboundLocalError；用 链id:节点index 作去重键
                bid = f"{cid}:{node.get('index', '?')}"
                if bid in seen_ids:
                    continue
                seen_ids.add(bid)
                chain_candidates.append({
                    "searchable": searchable, "bid": bid, "title": title,
                    "body": body, "cid": cid, "timestamp": _node_timestamp(chain, node),
                    "node_index": int(node.get("index", 0)),
                    "topics": node.get("topics") or [],
                })

    # Phase 2: load buckets + build DF
    try:
        if norm_pid:
            buckets = bucket_mgr._collect_list_entries_by_project(
                norm_pid, include_archive=False
            )
            if buckets:
                buckets = bucket_mgr._hydrate_buckets_content(buckets)
        else:
            buckets = await bucket_mgr.list_all(
                include_archive=False, include_content=True
            )
        if not norm_pid:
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

    # ── New scoring knobs (Phase: precision tuning) ──
    min_kw_ratio = float(mm.get("min_keyword_ratio", 0.0))
    prox_bonus = float(mm.get("proximity_bonus", 0.0))
    prox_window = int(mm.get("proximity_window", 200))

    # Phase 3: score chain nodes WITH df
    for cc in chain_candidates:
        sc = score_text_match(cc["searchable"], kw, mode, df=bigram_df,
                              proximity_bonus=prox_bonus, proximity_window=prox_window)
        hits.append({
            "id": cc["bid"],
            "title": cc["title"],
            "timestamp": cc["timestamp"],
            "chain_id": cc.get("cid"),
            "node_index": cc["node_index"],
            "summary": _summary(cc["body"]),
            "score": round(sc, 4),
            "match_mode": mode,
            "source": "chain",
            "topics": cc["topics"],
            **_project_meta_fields(cc.get("metadata")),
        })

    # Phase 4: score buckets WITH df
    for b in buckets:
        bid = b.get("id", "")
        if not bid or bid in seen_ids:
            continue
        meta = b.get("metadata", {}) or {}
        title = meta.get("name") or bid
        body = b.get("content") or ""
        embed_text = meta.get("embedding_text") or ""
        searchable = f"{title}\n{body}"
        if embed_text:
            searchable += f"\n{embed_text}"
        if not text_matches_query(searchable, kw, mode, extra_keywords=kws, min_keyword_ratio=min_kw_ratio):
            continue
        seen_ids.add(bid)
        sc = score_text_match(searchable, kw, mode, df=bigram_df,
                              proximity_bonus=prox_bonus, proximity_window=prox_window)
        hits.append({
            "id": bid,
            "title": title,
            "timestamp": meta.get("last_active") or meta.get("created") or "",
            "chain_id": meta.get("chain_id"),
            "node_index": meta.get("node_index"),
            "summary": _summary(body, embedding_text=embed_text),
            "score": round(sc, 4),
            "match_mode": mode,
            "source": meta.get("type") or "bucket",
            "topics": meta.get("domain") or [],
            **_project_meta_fields(meta),
        })

    # ── Vector pass: first-class citizen, not supplement ────────────
    if sem_enabled and emb_available:
        vector_hits = await _vector_search(
            kw, config, bucket_mgr, embedding_engine, limit, seen_ids,
            project_id=norm_pid,
        )
        # Merge: for items found by both, take max score
        by_id: dict[str, dict] = {}
        for h in hits:
            by_id[h["id"]] = h
        for vh in vector_hits:
            vid = vh["id"]
            if vid in by_id:
                existing = by_id[vid]
                existing["score"] = round(max(float(existing.get("score", 0)), float(vh.get("score", 0))), 4)
                existing["vector_score"] = round(float(vh.get("score", 0)), 4)
                if existing.get("match_mode") == "fuzzy" and float(vh.get("score", 0)) > float(existing.get("score", 0)):
                    existing["match_mode"] = "hybrid"
            else:
                by_id[vid] = vh
        hits = list(by_id.values())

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

    # ── Min score gate: drop low-confidence noise ──
    min_score_val = float(mm.get("min_score", 0.0))
    if min_score_val > 0:
        filtered = [h for h in hits if float(h.get("score", 0)) >= min_score_val]
        if len(filtered) < len(hits):
            logger.debug(
                "min_score=%.2f filtered %d->%d hits for query %r",
                min_score_val, len(hits), len(filtered), kw[:60],
            )
        hits = filtered

    return hits[:limit]


async def _vector_search(
    keyword: str,
    config: dict,
    bucket_mgr: "BucketManager",
    embedding_engine: "EmbeddingEngine",
    limit: int,
    seen_ids: set[str],
    project_id: str = "",
) -> list[dict]:
    """Independent vector search — first-class citizen, not a supplement to fuzzy.

    Scores chain nodes + buckets by cosine similarity to the query embedding.
    Does NOT filter by seen_ids — caller merges with fuzzy results after.
    """
    from utils import normalize_project_id

    norm_pid = normalize_project_id(project_id)
    mm = config.get("memory_match", {}) or {}
    min_cos = float(mm.get("semantic_min_cosine", 0.55))
    try:
        qvec = await embedding_engine._generate_embedding(keyword)
        if not qvec:
            return []
    except Exception as e:
        logger.debug(f"vector search embed failed: {e}")
        return []

    out: list[dict] = []
    local_seen: set[str] = set()

    # Chain nodes (skipped when project_id is set — chains lack project_id)
    if not norm_pid:
        cs = ChainStore(config)
        for chain in cs.list_all():
            cid = chain.get("id", "")
            for node in chain.get("nodes") or []:
                bid = str(node.get("legacy_bucket_id") or f"chain:{cid}:{node.get('index')}")
                if bid in local_seen:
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
                local_seen.add(bid)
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
                    **_project_meta_fields({}),
                })

    # Buckets (non-chain)
    try:
        if norm_pid:
            buckets = bucket_mgr._collect_list_entries_by_project(
                norm_pid, include_archive=False
            )
            project_ids = {b["id"] for b in buckets}
            vec_hits = await embedding_engine.search_similar(keyword, top_k=max(80, limit * 3))
            allowed_ids = {bid for bid, _ in vec_hits if bid in project_ids}
            buckets = [b for b in buckets if b["id"] in allowed_ids]
            if buckets:
                buckets = bucket_mgr._hydrate_buckets_content(buckets)
        else:
            buckets = await bucket_mgr.list_all(
                include_archive=False, include_content=True
            )
    except Exception:
        buckets = []
    for b in buckets:
        bid = b.get("id", "")
        if not bid or bid in local_seen:
            continue
        body = (b.get("content") or "")[:800]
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
        local_seen.add(bid)
        meta = b.get("metadata", {}) or {}
        title = meta.get("name") or bid
        out.append({
            "id": bid,
            "title": title,
            "timestamp": meta.get("last_active") or meta.get("created") or "",
            "chain_id": meta.get("chain_id"),
            "node_index": meta.get("node_index"),
            "summary": _summary(body, embedding_text=meta.get("embedding_text", "")),
            "score": round(cos, 4),
            "match_mode": "semantic",
            "source": meta.get("type") or "bucket",
            "topics": meta.get("domain") or [],
            **_project_meta_fields(meta),
        })

    out.sort(key=lambda h: -float(h.get("score", 0)))
    return out[:limit]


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
