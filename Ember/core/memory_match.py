# ============================================================
# Module: Memory text matching (memory_match.py)
# Fuzzy / exact keyword matching for query & surfacing.
# ============================================================

from __future__ import annotations

import math
import re
from typing import Iterable

from utils import detect_text_language

KW_SPLIT_RE = re.compile(r"[\s,，、;；/|]+")
CJK_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
ASCII_TOKEN_RE = re.compile(r"[a-zA-Z0-9]{3,}")

# ── Jieba-backed tokenizer ─────────────────────────────────
# Lazy import so the file can be loaded even if jieba is absent.
# Call _ensure_jieba() before any jieba-dependent function.

_JIEBA_AVAILABLE: bool | None = None  # tri-state: None=unchecked, True/False


def _ensure_jieba() -> bool:
    global _JIEBA_AVAILABLE
    if _JIEBA_AVAILABLE is None:
        try:
            import jieba  # noqa: F401
            _JIEBA_AVAILABLE = True
        except ImportError:
            _JIEBA_AVAILABLE = False
    return _JIEBA_AVAILABLE


# ── Semantic token classes ─────────────────────────────────
# Question words — closed set, always treated as non-core.
_QUESTION_TOKENS: frozenset[str] = frozenset({
    "什么", "怎么", "哪里", "哪儿", "哪个", "多少", "多久",
    "干嘛", "为什么", "怎么样", "什么样", "干什么",
    "叫", "吗", "呢", "吧", "几",
})

# Pure function / structural words that carry no semantic content.
# They are allowed to appear as tokens (don't block matching) but are
# never treated as core anchors for the "all core absent" penalty.
_VIRTUAL_WORDS: frozenset[str] = frozenset({
    "的", "了", "是", "在", "和", "也", "都", "就",
    "还", "要", "会", "能", "很", "太", "最", "更",
    "又", "只", "才", "总", "被", "把", "对", "从",
    "到", "去", "上", "下", "里", "外", "这", "那",
    "我", "你", "他", "她", "它", "说", "着", "过",
    "来", "得", "给", "让", "吗", "吧", "呢", "啊",
    "好", "看", "想", "做", "用", "做", "办",
})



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
    """Chinese keyword extraction (jieba tokens + bigram fuzzy overlay)."""
    q = (text or "").strip()
    if not q:
        return []
    out: list[str] = []
    seen: set[str] = set()

    # ── jieba tokenization (core words with length ≥ 1, all semantics kept) ──
    if _ensure_jieba():
        import jieba
        for tok in jieba.cut(q):
            tok = tok.strip()
            if not tok or not re.match(r"[\u4e00-\u9fff]", tok):
                continue
            if tok in _VIRTUAL_WORDS or tok in seen:
                continue
            seen.add(tok)
            out.append(tok)
    else:
        # Fallback: old CJK_TOKEN_RE (≥2 CJK run)
        for tok in CJK_TOKEN_RE.findall(q):
            if tok not in seen:
                seen.add(tok)
                out.append(tok)

    # ── ASCII tokens ──
    for tok in ASCII_TOKEN_RE.findall(q):
        low = tok.lower()
        if low not in seen:
            seen.add(low)
            out.append(low)

    if not out and len(q) >= 2:
        out = [q.lower()]

    # ── Bigram overlay (captures short CJK collocations that jieba might split) ──
    if fuzzy:
        for gram in extract_bigrams(q):
            if gram not in seen and gram not in _VIRTUAL_WORDS:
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
    min_keyword_ratio: float = 0.0,
) -> bool:
    """Return True if query matches haystack under fuzzy or exact rules.

    min_keyword_ratio: if >0, requires at least this fraction of query
    keywords to appear in haystack before returning True. Default 0.0
    preserves the old any-keyword-match behavior."""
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

    if min_keyword_ratio > 0 and len(kws) >= 2:
        matched = sum(1 for kw in kws if kw.lower() in text)
        if matched / len(kws) < min_keyword_ratio:
            return False

    return any(kw.lower() in text for kw in kws)


def score_text_match(
    haystack: str, query: str, mode: str = "fuzzy",
    *, df: dict[str, int] | None = None,
    proximity_bonus: float = 0.0,
    proximity_window: int = 200,
) -> float:
    """Relevance score for ranking query results.

    When *df* (document-frequency map) is provided, uses IDF weighting
    so that rare keywords contribute more than common ones.
    Without *df* behaves identically to the old equal-weight ratio.

    proximity_bonus: if >0 and >=50% of matched keywords cluster within
    proximity_window characters, adds this bonus to the final score.
    This penalizes trap queries whose keywords scatter randomly."""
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

    # --- Compute keyword match positions for proximity check ---
    matched_positions: list[int] = []
    if df:
        total_docs = max(len(df), 1)
        score_numer = 0.0
        score_denom = 0.0
        for kw in kws:
            kw_lower = kw.lower()
            kw_df = df.get(kw, 1)
            idf = math.log((total_docs + 1) / (kw_df + 1)) + 1
            pos = text.find(kw_lower)
            if pos >= 0:
                score_numer += idf
                matched_positions.append(pos)
            score_denom += idf
        ratio = score_numer / score_denom if score_denom > 0 else 0.0
    else:
        hits = 0
        for kw in kws:
            pos = text.find(kw.lower())
            if pos >= 0:
                hits += 1
                matched_positions.append(pos)
        ratio = hits / len(kws) if kws else 0.0

    # --- Keyword proximity bonus ---
    prox = 0.0
    if proximity_bonus > 0 and len(matched_positions) >= 2:
        matched_positions.sort()
        # Sliding window: find range covering >=50% of matched positions
        half = max(1, len(matched_positions) // 2)
        min_span = float("inf")
        for i in range(len(matched_positions) - half + 1):
            span = matched_positions[i + half - 1] - matched_positions[i]
            if span < min_span:
                min_span = span
        if min_span <= proximity_window:
            prox = proximity_bonus

    title_bonus = 0.15 if any(kw.lower() in text[:80] for kw in kws) else 0.0
    return min(1.0, ratio * 0.85 + title_bonus + prox)


# ── Content-anchor penalty (trap suppression without min_score) ─────────────────
# Core-token anchor check: query whose non-question non-virtual tokens all
# have document-frequency 0 in the corpus is treated as "unanchored".
# Score multiplier for unanchored queries (default 0.15).

_DF_CACHE: dict[tuple, dict[str, int]] = {}


def _core_tokens_from_query(query: str) -> list[str]:
    """Extract content-bearing (non-question, non-virtual) tokens from a query."""
    if not _ensure_jieba():
        toks = extract_bigrams(query)
        return [t for t in toks if t not in _QUESTION_TOKENS and t not in _VIRTUAL_WORDS]
    import jieba
    return [
        tok for tok in jieba.cut(query)
        if tok.strip()
        and re.match(r"[\u4e00-\u9fff]", tok)
        and tok not in _VIRTUAL_WORDS
        and tok not in _QUESTION_TOKENS
    ]


def build_token_df(buckets: list[dict]) -> dict[str, int]:
    """Compute document frequency for every CJK token (jieba) across bucket contents."""
    cache_key = tuple(sorted(b.get("id", "") for b in buckets))
    if cache_key in _DF_CACHE:
        return _DF_CACHE[cache_key]

    df: dict[str, int] = {}
    has_jieba = _ensure_jieba()

    for b in buckets:
        body = b.get("content") or b.get("summary") or ""
        seen: set[str] = set()

        if has_jieba:
            import jieba
            for tok in jieba.cut(body):
                if tok.strip() and re.match(r"[\u4e00-\u9fff]", tok) and tok not in seen:
                    seen.add(tok)
                    df[tok] = df.get(tok, 0) + 1
        else:
            for gram in extract_bigrams(body):
                if gram not in seen and gram not in _VIRTUAL_WORDS:
                    seen.add(gram)
                    df[gram] = df.get(gram, 0) + 1

    _DF_CACHE[cache_key] = df
    return df


def content_cores_are_all_absent(query: str, df: dict[str, int]) -> bool:
    """Return True if every core (non-question, non-virtual) token in query has df=0."""
    ct = _core_tokens_from_query(query)
    if not ct:
        return False
    return all(df.get(t, 0) == 0 for t in ct)


# Legacy alias — keep existing callers working
build_bigram_df = build_token_df
content_bigrams_are_all_absent = content_cores_are_all_absent
