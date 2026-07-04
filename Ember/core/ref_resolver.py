# ============================================================
# Module: Memory Ref Resolver (ref_resolver.py)
# Parse ref:xxx mentions and resolve to memory buckets.
# ============================================================

from __future__ import annotations

import re
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bucket_manager import BucketManager

logger = logging.getLogger("reverie.ref")

# ref:love-letter / REF:rule-tweak
REF_MENTION_RE = re.compile(r"(?:ref|REF):([\w][\w\-]*)")


def extract_ref_mentions(text: str) -> list[str]:
    """Return unique ref slugs mentioned in user text (without ref: prefix)."""
    if not text:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for m in REF_MENTION_RE.finditer(text):
        slug = (m.group(1) or "").strip().lower()
        if slug and slug not in seen:
            seen.add(slug)
            out.append(slug)
    return out


def normalize_ref_slug(ref: str | None) -> str:
    return (ref or "").strip().lower().removeprefix("ref:")


def bucket_matches_ref(meta: dict, slug: str) -> bool:
    """True if bucket metadata carries the given ref slug."""
    if not slug or not isinstance(meta, dict):
        return False
    slug = normalize_ref_slug(slug)
    stored = normalize_ref_slug(meta.get("ref"))
    if stored and stored == slug:
        return True
    for tag in meta.get("tags") or []:
        t = str(tag).strip().lower()
        if t == f"ref:{slug}" or t == slug:
            return True
    return False


async def resolve_ref_buckets(
    bucket_mgr: "BucketManager",
    refs: list[str],
    project_id: str = "",
) -> list[dict]:
    """Load full bucket dicts for each ref slug (deduped by bucket id)."""
    if not refs:
        return []
    norm_pid = (project_id or "").strip().lower()
    try:
        if norm_pid:
            all_b = bucket_mgr._collect_list_entries_by_project(
                norm_pid, include_archive=False
            )
        else:
            all_b = await bucket_mgr.list_all(include_archive=False)
    except Exception as e:
        logger.warning(f"resolve_ref_buckets list failed: {e}")
        return []

    hits: list[dict] = []
    seen_ids: set[str] = set()
    for slug in refs:
        slug = normalize_ref_slug(slug)
        if not slug:
            continue
        for b in all_b:
            bid = b.get("id", "")
            if not bid or bid in seen_ids:
                continue
            meta = b.get("metadata", {})
            if bucket_matches_ref(meta, slug):
                bb = dict(b)
                bb["retrieval_score"] = 1.0
                bb["cosine_score"] = 1.0
                bb["score"] = 100.0
                bb["ref_match"] = slug
                bb["vector_match"] = False
                hits.append(bb)
                seen_ids.add(bid)
    return hits


async def surfacing_search_with_refs(
    bucket_mgr: "BucketManager",
    query: str,
    limit: int,
    config: dict,
    domain_filter: list[str] | None = None,
    project_id: str = "",
) -> list[dict]:
    """
    Ref-first surfacing:
    1. If query mentions ref:xxx → return those buckets only.
    2. Else vector search with high cosine threshold (no fragment/tag triggers).
    """
    norm_pid = (project_id or "").strip().lower()
    refs = extract_ref_mentions(query)
    if refs:
        chains_cfg = config.get("chains", {}) or {}
        if chains_cfg.get("enabled", True) and not norm_pid:
            try:
                from chain_surfacing import ChainSurfacing
                cs = ChainSurfacing(config)
                chain_hits = cs.surface_from_topics(query, limit=limit)
                if chain_hits:
                    return chain_hits[:limit]
            except Exception as e:
                logger.warning(f"chain ref surfacing failed, fallback buckets: {e}")
        resolved = await resolve_ref_buckets(bucket_mgr, refs, project_id=norm_pid)
        return resolved[:limit]

    surf = config.get("surfacing", {}) or {}
    mode = str(surf.get("retrieval_mode", "vector_primary")).strip().lower()
    min_cos = float(surf.get("min_cosine", 0.8))
    min_score = float(surf.get("min_retrieval_score") or min_cos)

    if mode == "vector_primary":
        matches = await bucket_mgr.vector_primary_search(
            query,
            limit=max(limit, 8),
            min_cosine=min_cos,
            tag_coarse_fuzz=int(surf.get("tag_coarse_fuzz", 28)),
            cosine_bypass=float(surf.get("cosine_bypass", 0.85)),
            recency_weight=float(surf.get("recency_weight", 0.05)),
            use_tag_gate=bool(surf.get("use_tag_gate", False)),
            domain_filter=domain_filter,
            project_id=norm_pid,
        )
    else:
        retrieval_cfg = config.get("retrieval", {}) or {}
        matches = await bucket_mgr.hybrid_search(
            query,
            limit=max(limit, 8),
            alpha=float(retrieval_cfg.get("bm25_weight", 0.3)),
            gamma=float(retrieval_cfg.get("recency_gamma", 0.1)),
            domain_filter=domain_filter,
            project_id=norm_pid,
        )

    return [
        m for m in matches
        if float(m.get("retrieval_score") or 0.0) >= min_score
    ][:limit]
