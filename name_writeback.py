# ============================================================
# Module: Name Write-back (name_writeback.py)
# Extract entity names from embedding_text and write back to
# bucket name field when the current name is empty or generic.
# 从 embedding_text 中提取实体名称，补回桶的 name 字段。
# ============================================================

from __future__ import annotations

import re
import logging
from typing import Optional

logger = logging.getLogger("reverie.name_writeback")

_SEGMENT_SPLIT_RE = re.compile(r"[^\u4e00-\u9fffA-Za-z0-9#+]+")

_ENTITY_SUFFIXES = [
    "公司", "集团", "大学", "学院", "医院", "银行",
    "先生", "女士", "老师", "同学", "朋友", "老板",
    "项目", "产品", "品牌",
]

_ENTITY_SUFFIX_SINGLE = frozenset({
    "市", "县", "区", "省", "国",
})

_NON_ENTITY = frozenset({
    "我们", "他们", "你们", "自己", "可以", "没有", "不是",
    "什么", "怎么", "为什么", "怎么样", "因为", "所以",
    "但是", "虽然", "如果", "然后", "已经", "还是",
    "知道", "觉得", "看到", "想到", "听到", "说了",
    "今天", "昨天", "明天", "早上", "晚上", "下午",
    "一些", "很多", "所有", "这个", "那个", "这些",
    "非常", "比较", "可能", "应该", "需要", "希望",
    "谢谢", "你好", "再见", "抱歉", "没事",
    "一个", "进行", "使用", "通过", "发布", "开发",
    "读书", "认识", "工作", "学习", "生活", "厉害",
    "天气", "很好", "不错", "还行", "一般", "去了",
    "开发", "读书", "发布", "出差",
})

_CJK_PREPOSITIONS = frozenset("的了在和与到对从被把向")


def _extract_entity_core(seg: str, suffix: str) -> str | None:
    """Walk back from suffix in seg to find entity boundary, stopping at prepositions."""
    idx = seg.find(suffix)
    if idx < 0:
        return None
    end = idx + len(suffix)
    # Walk back: stop at prepositions or non-CJK
    start = idx
    while start > 0:
        prev = seg[start - 1]
        if prev in _CJK_PREPOSITIONS:
            break
        if not ('\u4e00' <= prev <= '\u9fff'):
            break
        start -= 1
    entity = seg[start:end]
    # Strip prepositions from right edge too
    entity = entity.rstrip("".join(_CJK_PREPOSITIONS))
    if entity and entity not in _NON_ENTITY and 2 <= len(entity) <= 10:
        return entity
    return None


def extract_entity_names(text: str, max_names: int = 5) -> list[str]:
    if not text or not str(text).strip():
        return []

    t = str(text).strip()
    segments = _split_segments(t)
    scored: list[tuple[int, str]] = []

    for seg in segments:
        if seg in _NON_ENTITY or len(seg) > 20:
            continue

        # Multi-char suffixes (strong signal)
        for suffix in _ENTITY_SUFFIXES:
            entity = _extract_entity_core(seg, suffix)
            if entity:
                scored.append((8, entity))
                break

        # Single-char suffixes
        for suffix in _ENTITY_SUFFIX_SINGLE:
            if seg.endswith(suffix) and len(seg) > len(suffix):
                entity = seg.rstrip("".join(_CJK_PREPOSITIONS))
                if entity not in _NON_ENTITY and 2 <= len(entity) <= 6:
                    scored.append((4, entity))
                break

        # Short standalone CJK (2-3 chars, potential person name)
        cjk_count = sum(1 for c in seg if '\u4e00' <= c <= '\u9fff')
        if 2 <= cjk_count <= 3 and seg not in _NON_ENTITY:
            # Filter common verb-noun combos
            clean = seg.rstrip("".join(_CJK_PREPOSITIONS)).lstrip("".join(_CJK_PREPOSITIONS))
            if clean and clean not in _NON_ENTITY:
                scored.append((2, clean[:6]))

    # ── Sliding window person-name extraction for un-segmented embedding_text ──
    # Only count 2-3 char CJK substrings that appear >=2 times
    # AND appear at least once at a word boundary in the original text.
    t_clean = t.replace(" ", "").replace("\n", "")
    # Map clean positions back to word boundaries in original text
    boundary_positions: set[int] = set()
    clean_pos = 0
    for orig_i, ch in enumerate(t):
        if ch == " ":
            continue
        if clean_pos == 0 or (orig_i > 0 and t[orig_i - 1] == " "):
            boundary_positions.add(clean_pos)
        clean_pos += 1
    window_counts: dict[str, int] = {}
    at_boundary: set[str] = set()
    for i in range(len(t_clean) - 1):
        for win in (2, 3):
            if i + win > len(t_clean):
                break
            sub = t_clean[i:i + win]
            if not all('\u4e00' <= c <= '\u9fff' for c in sub):
                continue
            if sub in _NON_ENTITY:
                continue
            window_counts[sub] = window_counts.get(sub, 0) + 1
            if i in boundary_positions:
                at_boundary.add(sub)
    for sub, cnt in window_counts.items():
        if cnt >= 2 and len(sub) >= 2 and sub in at_boundary and sub not in {s for _, s in scored}:
            scored.append((1, sub))

    scored.sort(key=lambda x: -x[0])

    entities: list[str] = []
    seen: set[str] = set()
    for _, entity in scored:
        if entity in seen:
            continue
        seen.add(entity)
        entities.append(entity)
        if len(entities) >= max_names:
            break

    return entities


def _split_segments(text: str) -> list[str]:
    parts = _SEGMENT_SPLIT_RE.split(text)
    return [p.strip() for p in parts if len(p.strip()) >= 2]


def suggest_name_from_embedding_text(
    embedding_text: str | None,
    current_name: str = "",
    fallback_name: str = "",
) -> str | None:
    if not embedding_text or not str(embedding_text).strip():
        return None

    entities = extract_entity_names(str(embedding_text))
    if not entities:
        return None

    existing = (current_name or "").strip()
    # If current name is empty or a bucket-id placeholder, replace entirely
    if not existing or len(existing) < 2 or existing.startswith("b_"):
        suggested = "·".join(entities[:2])
        if len(suggested) > 30:
            suggested = suggested[:30]
        logger.info(
            f"Name write-back: {fallback_name or '?'} -> '{suggested}' (from embedding_text entities)"
        )
        return suggested

    # Existing name is meaningful — only append entities not already in it
    missing = [e for e in entities if e not in existing]
    if not missing:
        return None
    suffix = "·" + "·".join(missing[:2])
    suggested = existing + suffix
    if len(suggested) > 40:
        suggested = suggested[:40]
    logger.info(
        f"Name write-back: '{existing}' -> '{suggested}' (appended entities: {missing[:2]})"
    )
    return suggested


async def write_back_name_if_needed(
    bucket_id: str,
    bucket_data: dict,
    bucket_mgr,
) -> bool:
    meta = bucket_data.get("metadata", {}) or {}
    embedding_text = meta.get("embedding_text")
    current_name = meta.get("name", "")

    suggested = suggest_name_from_embedding_text(
        embedding_text=embedding_text,
        current_name=current_name,
        fallback_name=bucket_id,
    )

    if not suggested:
        return False

    try:
        await bucket_mgr.update(bucket_id, name=suggested)
        return True
    except Exception as e:
        logger.warning(f"Name write-back failed for {bucket_id}: {e}")
        return False