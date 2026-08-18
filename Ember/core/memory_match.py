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
    "哪一天", "时候",
})

# Pure function / structural words that carry no semantic content.
# They are allowed to appear as tokens (don't block matching) but are
# never treated as core anchors for the "all core absent" penalty.
_VIRTUAL_WORDS: frozenset[str] = frozenset({
    "的", "了", "是", "在", "和", "也", "都", "就",
    "还", "要", "会", "能", "很", "太", "最", "更",
    "又", "只", "才", "总", "被", "把", "对", "从",
    "到", "上", "下", "里", "外", "这", "那",
    "我", "你", "他", "她", "它", "着", "过",
    "来", "得", "给", "让", "吗", "吧", "呢", "啊",
})

# ═════════════════════════════════════════════════════════════
# 屏蔽表 + 触发层（2026-08-16 用户定稿 v2）
# 流水线：触发层（屏蔽前）→ jieba 切词（≥2 字，无顺切）→ 屏蔽
#   触发层：数字/日期/时间格式串、《》保护词、今天/昨天解析、
#           地点意图（哪里/哪儿/哪）、回顾意图（之前）
#   屏蔽层：仅疑问词表（先切词再过滤，不拆原文，不伤复合词）
# ═════════════════════════════════════════════════════════════

# 屏蔽表 = 疑问词 + 纯代词/结构词（先 jieba 切词、后在分词结果上过滤）
# 疑问词：什么/怎么/哪里…（含复合「哪一天」「时候」）
# 结构词：的/是/你/了（纯代词与系词，检索价值极低）
# 注意：保留「我」——它指向「用户本人」，删除会丢失指代信息；
#      通过「我→用户名」映射在卡片侧统一替换，而非简单屏蔽。
_DEFAULT_STOPWORDS: frozenset[str] = frozenset({
    "什么", "怎么", "哪里", "哪儿", "哪个", "多少", "多久",
    "干嘛", "为什么", "怎么样", "什么样", "干什么",
    "叫", "吗", "呢", "吧", "几",
    "哪一天", "时候",
    "的", "是", "你", "了",
})

# ── 触发词（屏蔽前读取；哪里/哪儿 触发地点意图后仍会被屏蔽） ──
_TRIGGER_DATE: frozenset[str] = frozenset({"日期", "几号", "什么时候", "时候", "哪一天"})
_TRIGGER_TIME: frozenset[str] = frozenset({"时间", "多久", "多长时间", "几点", "哪一天"})
_TRIGGER_NUMBER: frozenset[str] = frozenset({"多少", "钱", "多长", "多重", "几"})
_TRIGGER_LOCATION: frozenset[str] = frozenset({"哪里", "哪儿", "哪"})
_TRIGGER_RETRO: frozenset[str] = frozenset({"之前"})

# ── 数字/日期/时间格式（③ 格式索引） ──
_DATE_RE = re.compile(r"\d{1,2}月\d{1,2}(?:[日号])?")
_TIME_RE = re.compile(
    r"\d{1,3}小时(?:\d{1,2}分)?(?:\d{1,2}秒)?"
    r"|\d{1,2}分\d{1,2}秒"
    r"|\d{1,2}:\d{2}(?::\d{2})?"
)
_UNIT_PAT = (
    r"千米|公里|公斤|块钱|个月|小时|分钟"
    r"|元|块|万|千|百|%|米|斤|克|岁|次|天|周|月|年|人|个|台|张|条|杯|碗|份|首|部|本|只|辆|套|盒|瓶|包|件|双|层|间|家|座|栋"
)
_AMOUNT_RE = re.compile(rf"\d+(?:\.\d+)?(?:{_UNIT_PAT})")
_PURE_NUM_RE = re.compile(r"(?<![A-Za-z0-9])\d{2,}(?![A-Za-z0-9])")
_BOOK_RE = re.compile(r"《([^》]{1,40})》")
_LOC_SUFFIX_RE = re.compile(r"[\u4e00-\u9fff]{2,}(?:市|省|区|县|路|街|道|镇|村|山|湖|海|江|河|岛|园|寺|馆|桥|站|城|州)$")


def _resolve_stopwords(config: dict | None) -> frozenset[str]:
    mm = (config or {}).get("memory_match", {}) or {}
    extra = mm.get("stopwords")
    if isinstance(extra, (list, tuple, set)):
        return _DEFAULT_STOPWORDS | {str(w).strip() for w in extra if str(w).strip()}
    return _DEFAULT_STOPWORDS


def _relative_date_token(config: dict | None, delta_days: int) -> str:
    """今天/昨天 → 按提问时间解析成 X月X日 字面量（日期格式检索词）。"""
    import datetime as _dt
    mm = (config or {}).get("memory_match", {}) or {}
    anchor = str(mm.get("temporal_now") or "").strip()
    try:
        now = _dt.datetime.fromisoformat(anchor) if anchor else _dt.datetime.now()
    except ValueError:
        now = _dt.datetime.now()
    d = now + _dt.timedelta(days=delta_days)
    return f"{d.month}月{d.day}"


def _norm_fmt(tok: str) -> str:
    """格式串归一：日期去日/号后缀（10月18日→10月18），其余保留字面量。"""
    t = tok.strip()
    if _DATE_RE.fullmatch(t) and (t.endswith("日") or t.endswith("号")):
        return t[:-1]
    return t


def query_format_scan(text: str, config: dict | None = None) -> dict:
    """触发层扫描（屏蔽前调用）。

    返回:
      date/time/number/location/retro: 意图标志
      date_lits/time_lits/number_lits: 查询侧提取的格式字面量
      book_tokens: 《》保护词（去书名号，不拆不屏蔽）
      today_tok/yesterday_tok: 今天/昨天 解析出的日期字面量（或 None）
    """
    q = (text or "").strip()
    # 数字两侧的空格去掉（"1 小时 02 分" → "1小时02分"，正常对话会出现）
    q = re.sub(r"(?<=\d)\s+", "", q)
    q = re.sub(r"\s+(?=\d)", "", q)
    out = {
        "date": False, "time": False, "number": False,
        "location": False, "retro": False,
        "date_lits": [], "time_lits": [], "number_lits": [],
        "book_tokens": [], "today_tok": None, "yesterday_tok": None,
    }
    if not q:
        return out

    for m in _BOOK_RE.finditer(q):
        inner = m.group(1).strip()
        if inner and inner not in out["book_tokens"]:
            out["book_tokens"].append(inner)

    # 裸"几"只作为数量触发词；"几点/几号"是时间/日期触发词，排除重叠
    q_no_clock = q.replace("几点", "").replace("几号", "")
    out["date"] = any(w in q for w in _TRIGGER_DATE)
    out["time"] = any(w in q for w in _TRIGGER_TIME)
    out["number"] = any(w in q_no_clock for w in _TRIGGER_NUMBER)
    out["location"] = any(w in q for w in _TRIGGER_LOCATION)
    out["retro"] = any(w in q for w in _TRIGGER_RETRO)

    if out["date"] or out["time"] or out["number"]:
        for m in _DATE_RE.finditer(q):
            t = _norm_fmt(m.group(0))
            if t and t not in out["date_lits"]:
                out["date_lits"].append(t)
        for m in _TIME_RE.finditer(q):
            t = m.group(0).strip()
            if t and t not in out["time_lits"]:
                out["time_lits"].append(t)
        for m in _AMOUNT_RE.finditer(q):
            t = m.group(0).strip()
            if t and t not in out["number_lits"]:
                out["number_lits"].append(t)

    if "今天" in q:
        out["today_tok"] = _relative_date_token(config, 0)
    if "昨天" in q:
        out["yesterday_tok"] = _relative_date_token(config, -1)
    return out


def card_format_tokens(
    title: str,
    summary: str,
    *,
    date: bool = False,
    time: bool = False,
    number: bool = False,
) -> tuple[list[str], list[str]]:
    """卡侧格式提取（触发词存在且查询侧无对应字面量时调用）。

    只在标注面（title + summary，① 专有值保留规则的落点）上提取，
    不扫 excerpt/content——原始对话里的 ID/时间戳/轮次号会产生假数字。
    已提取的格式串从后续扫描中抹掉（日期里的数字不再重复计入纯数字）。
    返回 (title_toks, body_toks)：与普通检索词同权（标题 +15 / 正文 +5）。
    """
    title_toks: list[str] = []
    body_toks: list[str] = []
    seen: set[str] = set()

    def _collect(text: str, in_title: bool) -> None:
        buf = text or ""
        # 数字两侧的空格去掉（与查询侧一致）
        buf = re.sub(r"(?<=\d)\s+", "", buf)
        buf = re.sub(r"\s+(?=\d)", "", buf)
        if date:
            for m in _DATE_RE.finditer(buf):
                t = _norm_fmt(m.group(0))
                if t and t not in seen:
                    seen.add(t)
                    (title_toks if in_title else body_toks).append(t)
            buf = _DATE_RE.sub(" ", buf)
        if time:
            for m in _TIME_RE.finditer(buf):
                t = m.group(0).strip()
                if t and t not in seen:
                    seen.add(t)
                    (title_toks if in_title else body_toks).append(t)
            buf = _TIME_RE.sub(" ", buf)
        if number:
            for m in _AMOUNT_RE.finditer(buf):
                t = m.group(0).strip()
                if t and t not in seen:
                    seen.add(t)
                    (title_toks if in_title else body_toks).append(t)
            buf = _AMOUNT_RE.sub(" ", buf)
            for m in _PURE_NUM_RE.finditer(buf):
                t = m.group(0).strip()
                if t and t not in seen:
                    seen.add(t)
                    (title_toks if in_title else body_toks).append(t)

    _collect(title, True)
    _collect(summary, False)
    return title_toks, body_toks


def card_location_tokens(
    title: str,
    body_text: str,
) -> tuple[list[str], list[str]]:
    """地点意图（哪里/哪儿/哪）：卡侧地名 token 提取。

    jieba.posseg 的 ns 词性 + 地名后缀模式兜底（X市/X路/X街…）。
    返回 (title_toks, body_toks)，与普通检索词同权。
    """
    title_toks: list[str] = []
    body_toks: list[str] = []
    seen: set[str] = set()

    def _add(tok: str, in_title: bool) -> None:
        tok = tok.strip()
        if len(tok) < 2 or tok in seen:
            return
        seen.add(tok)
        (title_toks if in_title else body_toks).append(tok)

    def _scan(text: str, in_title: bool) -> None:
        if not text:
            return
        try:
            if _ensure_jieba():
                import jieba.posseg as pseg
                for word, flag in pseg.cut(text):
                    if flag == "ns" and re.match(r"[\u4e00-\u9fff]", word):
                        _add(word, in_title)
        except Exception:
            pass
        for m in _LOC_SUFFIX_RE.finditer(text):
            _add(m.group(0), in_title)

    _scan(title or "", True)
    if body_text:
        for line in str(body_text).split("\n"):
            _scan(line, False)
    return title_toks, body_toks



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


def normalize_person_refs(text: str, config: dict | None = None) -> str:
    """「我」→ 用户名（未配置 profile_name 时统一为「用户」）。

    查询侧与卡侧共用同一替换，保证指代一致命中：
    query「我叫什么」→「用户叫什么」，卡面「我叫予安」→「用户叫予安」。
    仅替换单字「我」（指代用户本人）；「我们」等复数不受影响。
    """
    mm_cfg = (config or {}).get("memory_match", {}) or {}
    me_word = (str(mm_cfg.get("profile_name") or "").strip()) or "用户"
    return re.sub(r"我(?!们)", me_word, text or "")


def _extract_keywords_zh(text: str, *, fuzzy: bool = False, config: dict | None = None) -> list[str]:
    """中文检索词提取（2026-08-16 用户定稿流水线 v3）：
    触发层（屏蔽前）→ jieba 切词 + 2词滑动顺切（去重）→ 屏蔽（疑问词，切词结果上过滤）。
    无整句兜底：切词+屏蔽后为空就为空（空=分词/屏蔽问题，不掩盖）。
    """
    q = (text or "").strip()
    if not q:
        return []
    # 数字两侧的空格去掉（"1 小时 02 分" → "1小时02分"，正常对话会出现）
    q = re.sub(r"(?<=\d)\s+", "", q)
    q = re.sub(r"\s+(?=\d)", "", q)
    out: list[str] = []
    seen: set[str] = set()

    # ── 人称归一化（切词前，原文层）：「我」→ 用户名（空则「用户」）──
    # 在原文层替换，让 jieba 把「晓雨」当完整实体切出，而非把「我」丢弃/黏进 bigram。
    q = normalize_person_refs(q, config)

    # ── 触发层（屏蔽前）──
    scan = query_format_scan(q, config)
    fmt_tokens: list[str] = []
    # 查询侧格式串一律入索引（不依赖触发词：陈述句里的"1小时02分"也是可检索信息）
    # 按 日期→时间→金额 顺序提取，上一类已提取的片段先抹掉，避免"1小时"这类子串重复入列
    for res, norm in ((_DATE_RE, True), (_TIME_RE, False), (_AMOUNT_RE, False)):
        for m in res.finditer(q):
            t = _norm_fmt(m.group(0)) if norm else m.group(0).strip()
            if t and t not in seen:
                seen.add(t)
                fmt_tokens.append(t)
        q = res.sub(" ", q)
    for tok in scan["book_tokens"]:
        if tok not in seen:
            seen.add(tok)
            fmt_tokens.append(tok)
    for tok in (scan["today_tok"], scan["yesterday_tok"]):
        if tok and tok not in seen:
            seen.add(tok)
            fmt_tokens.append(tok)
    # 《》片段从原文抹掉（避免被切词拆散）
    for m in _BOOK_RE.finditer(q):
        q = q.replace(m.group(0), " ")

    # ── 分词层：jieba 切词（保留单字），fuzzy 时叠加 2 词顺切 ──
    stop = _resolve_stopwords(config)
    if _ensure_jieba():
        import jieba
        for tok in jieba.cut(q):
            tok = tok.strip()
            if not tok or not re.match(r"[\u4e00-\u9fff]", tok):
                continue
            if tok in seen:
                continue
            seen.add(tok)
            out.append(tok)
    else:
        for tok in CJK_TOKEN_RE.findall(q):
            if tok in seen:
                continue
            seen.add(tok)
            out.append(tok)
    if fuzzy:
        for gram in extract_bigrams(q):
            if gram in seen:
                continue
            seen.add(gram)
            out.append(gram)

    # ── 屏蔽层：切词结果上过滤疑问词 ──
    out = [tok for tok in out if tok not in stop]

    # ── ASCII tokens ──
    for tok in ASCII_TOKEN_RE.findall(q):
        low = tok.lower()
        if low not in seen:
            seen.add(low)
            out.append(low)

    # 无整句兜底：切词+屏蔽后为空就返回空
    return fmt_tokens + out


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


def extract_keywords(text: str, *, fuzzy: bool = False, config: dict | None = None) -> list[str]:
    """Split query into searchable keyword segments (language-aware)."""
    q = (text or "").strip()
    if not q:
        return []
    lang = detect_text_language(q)
    if lang == "en":
        return _extract_keywords_en(q, fuzzy=fuzzy)
    return _extract_keywords_zh(q, fuzzy=fuzzy, config=config)


def keywords_for_search(query: str, mode: str = "fuzzy", config: dict | None = None) -> list[str]:
    return extract_keywords(query, fuzzy=(mode == "fuzzy"), config=config)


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
