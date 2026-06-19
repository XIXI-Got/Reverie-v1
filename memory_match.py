# ============================================================
# Module: Memory text matching (memory_match.py)
# Fuzzy / exact keyword matching for query & surfacing.
# ============================================================

from __future__ import annotations

import re
from typing import Iterable

from utils import detect_text_language

KW_SPLIT_RE = re.compile(r"[\s,，、;；/|]+")
CJK_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
ASCII_TOKEN_RE = re.compile(r"[a-zA-Z0-9]{3,}")



def resolve_match_mode(config: dict, override: str | None = None) -> str:
    if override and str(override).strip().lower() in ("fuzzy", "exact"):
        return str(override).strip().lower()
    mm = config.get("memory_match", {}) or {}
    mode = str(mm.get("default_mode", "fuzzy")).strip().lower()
    return mode if mode in ("fuzzy", "exact") else "fuzzy"


def resolve_surfacing_match_mode(config: dict) -> str:
    """Auto-surfacing match mode (independent from /query explore setting)."""
    surf = config.get("surfacing", {}) or {}
    mode = str(surf.get("match_mode", "fuzzy")).strip().lower()
    if mode in ("fuzzy", "exact"):
        return mode
    return "fuzzy"


def extract_bigrams(text: str) -> list[str]:
    """2-char sliding windows for Chinese substring recall (e.g. 编程→软件编程)."""
    q = (text or "").strip()
    out: list[str] = []
    seen: set[str] = set()
    for i in range(max(0, len(q) - 1)):
        gram = q[i : i + 2]
        if re.fullmatch(r"[\u4e00-\u9fff]{2}", gram) and gram not in seen:
            seen.add(gram)
            out.append(gram)
    return out


def _extract_keywords_zh(text: str, *, fuzzy: bool = False) -> list[str]:
    """Chinese keyword extraction (CJK runs + optional bigram fuzzy)."""
    q = (text or "").strip()
    parts = [p.strip() for p in KW_SPLIT_RE.split(q) if p.strip()]
    if not parts:
        parts = [q]
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        for tok in CJK_TOKEN_RE.findall(part):
            if tok not in seen:
                seen.add(tok)
                out.append(tok)
        for tok in ASCII_TOKEN_RE.findall(part):
            low = tok.lower()
            if low not in seen:
                seen.add(low)
                out.append(low)
        if len(part) >= 2 and part not in seen and not CJK_TOKEN_RE.search(part):
            low = part.lower()
            if low not in seen:
                seen.add(low)
                out.append(low)
    if not out and len(q) >= 2:
        out = [q.lower()]
    if fuzzy:
        for gram in extract_bigrams(q):
            if gram not in seen:
                seen.add(gram)
                out.append(gram)
    return out


def _extract_keywords_en(text: str, *, fuzzy: bool = False) -> list[str]:
    """English keyword extraction (whitespace split + alnum tokens)."""
    q = (text or "").strip()
    parts = [p.strip() for p in KW_SPLIT_RE.split(q) if p.strip()]
    if not parts:
        parts = [q]
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        for tok in ASCII_TOKEN_RE.findall(part):
            low = tok.lower()
            if low not in seen:
                seen.add(low)
                out.append(low)
        if len(part) >= 2 and part not in seen and not CJK_TOKEN_RE.search(part):
            low = part.lower()
            if low not in seen:
                seen.add(low)
                out.append(low)
    if not out and len(q) >= 2:
        out = [q.lower()]
    # English fuzzy: no CJK bigrams; whole-query substring already handled upstream
    return out


def extract_keywords(text: str, *, fuzzy: bool = False) -> list[str]:
    """Split query into searchable keyword segments (language-aware)."""
    q = (text or "").strip()
    if not q:
        return []
    lang = detect_text_language(q)
    if lang == "en":
        return _extract_keywords_en(q, fuzzy=fuzzy)
    return _extract_keywords_zh(q, fuzzy=fuzzy)


def keywords_for_search(query: str, mode: str = "fuzzy") -> list[str]:
    return extract_keywords(query, fuzzy=(mode == "fuzzy"))


def expand_keywords(keywords: list[str], config: dict) -> list[str]:
    """Semantic associations: static config + dynamic runtime store (no embedding cost)."""
    mm = config.get("memory_match", {}) or {}
    if not bool(mm.get("use_static_associations", True)):
        return keywords

    try:
        from association_store import merged as merged_assoc
        buckets_dir = str(config.get("buckets_dir", "buckets"))
        assoc = merged_assoc(buckets_dir, config)
    except Exception:
        assoc = mm.get("associations") or {}

    if not isinstance(assoc, dict) or not assoc:
        return keywords

    out = list(keywords)
    seen = set(out)
    for kw in keywords:
        for alt in assoc.get(kw) or assoc.get(kw.lower()) or []:
            alt = str(alt).strip()
            if alt and alt not in seen:
                seen.add(alt)
                out.append(alt)
    return out


def text_matches_query(
    haystack: str,
    query: str,
    mode: str = "fuzzy",
    *,
    extra_keywords: Iterable[str] | None = None,
) -> bool:
    """Return True if query matches haystack under fuzzy or exact rules."""
    text = (haystack or "").strip().lower()
    q = (query or "").strip().lower()
    if not q:
        return True
    if not text:
        return False

    if mode == "exact":
        if q in text:
            return True
        kws = keywords_for_search(q, "exact")
        return bool(kws) and all(kw.lower() in text for kw in kws)

    # fuzzy: any keyword substring OR full query substring
    if q in text:
        return True
    kws = list(keywords_for_search(q, "fuzzy"))
    if extra_keywords:
        kws.extend([str(k).strip() for k in extra_keywords if str(k).strip()])
    if not kws:
        return q in text
    return any(kw.lower() in text for kw in kws)


def score_text_match(haystack: str, query: str, mode: str = "fuzzy") -> float:
    """Simple relevance score for ranking query results."""
    text = (haystack or "").strip().lower()
    q = (query or "").strip().lower()
    if not q or not text:
        return 0.0
    if mode == "exact" and q in text:
        return 1.0
    if q in text:
        return 0.95
    kws = keywords_for_search(q, mode)
    if not kws:
        return 0.0
    hits = sum(1 for kw in kws if kw.lower() in text)
    ratio = hits / len(kws) if kws else 0
    title_bonus = 0.15 if any(kw.lower() in text[:80] for kw in kws) else 0.0
    return min(1.0, (hits / len(kws)) * 0.85 + title_bonus)


# ── Content-anchor penalty (trap suppression without min_score) ─────────────────

_CONTENT_ANCHOR_STOPWORDS: frozenset[str] = frozenset({
    "什么", "怎么", "哪里", "哪儿", "那个", "这个", "我的", "你的", "他的",
    "她的", "我们", "你们", "他们", "她们", "名字", "时候", "知道", "觉得",
    "可以", "没有", "因为", "所以", "但是", "还是", "或者", "然后", "不过",
    "就是", "这样", "那样", "为什么", "多少", "多久", "干嘛", "已经",
    "工作", "城市", "哪个", "几个", "个人", "自己", "可能", "应该",
    "在哪", "练了", "了几", "几年", "年了", "我在", "专业", "业是",
    "有什", "么的", "份有", "做什", "么安",
})

_BIGRAM_DF_CACHE: dict[tuple, dict[str, int]] = {}


def build_bigram_df(buckets: list[dict]) -> dict[str, int]:
    """Compute document frequency for every CJK bigram across all bucket contents."""
    cache_key = tuple(sorted(b.get("id", "") for b in buckets))
    if cache_key in _BIGRAM_DF_CACHE:
        return _BIGRAM_DF_CACHE[cache_key]

    df: dict[str, int] = {}
    for b in buckets:
        body = b.get("content") or b.get("summary") or ""
        seen: set[str] = set()
        for gram in extract_bigrams(body):
            if gram not in seen:
                seen.add(gram)
                df[gram] = df.get(gram, 0) + 1
    _BIGRAM_DF_CACHE[cache_key] = df
    return df


def content_bigrams_are_all_absent(query: str, df: dict[str, int]) -> bool:
    """Return True if every non-stopword CJK bigram in query has df=0 in corpus."""
    toks = extract_bigrams(query)
    if not toks:
        return False

    content_toks = [t for t in toks if t not in _CONTENT_ANCHOR_STOPWORDS]
    if not content_toks:
        return False

    return all(df.get(t, 0) == 0 for t in content_toks)
