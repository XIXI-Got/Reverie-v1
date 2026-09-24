# ============================================================
# Module: Memory text matching (memory_match.py)
# Fuzzy / exact keyword matching for query & surfacing.
# ============================================================

from __future__ import annotations

import math
import os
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
    "什么", "怎么", "如何", "怎样", "哪里", "哪儿", "哪个", "多少", "多久",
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
    "什么", "怎么", "如何", "怎样", "哪里", "哪儿", "哪个", "多少", "多久",
    "干嘛", "为什么", "怎么样", "什么样", "干什么",
    "哪些", "分别",
    "叫", "吗", "呢", "吧", "几",
    "哪一天", "时候",
    "的", "是", "你", "了",
})

# ── 触发词（屏蔽前读取；哪里/哪儿 触发地点意图后仍会被屏蔽） ──
# 「什么时候/时候」从日期触发词移除：是早期语料无时间戳时遗留的 hack，现在轮次已带
# turn_id 时间戳，走时间索引预过滤即可，无需对卡片做日期格式扫描（否则把「5月/2月」等
# 日期词当 df≈0 的格式词喂进评分，制造假命中）。
_TRIGGER_DATE: frozenset[str] = frozenset({"日期", "几号", "哪一天", "哪个月", "哪月", "几月", "何时"})
_TRIGGER_TIME: frozenset[str] = frozenset({"时间", "多久", "多长时间", "几点", "哪一天"})
# 裸「几」从数量触发词移除：它会把「几次/几个/几岁」都当成数量意图，对卡片做数字扫描，
# 把「232/1070」等编号当 df≈0 格式词喂进评分。数量意图只在「数字+单位」（_AMOUNT_RE，
# 如 3次/10分钟）时才触发。
_TRIGGER_NUMBER: frozenset[str] = frozenset({"多少", "钱", "多长", "多重"})
# Bare「哪」also matches 哪个月/哪些/哪个, which are not location questions.
_TRIGGER_LOCATION: frozenset[str] = frozenset({"哪里", "哪儿"})
# 「哪里/哪儿」紧跟动词/否定/疑问补语 =「哪一部分」，非地点疑问（哪里没弄懂/哪儿不对劲）。
# 只有后面不跟这些字时才视为地点意图（父母住在哪里 / 过年回了哪里 → 地点）。
_LOC_EXCLUDE_RE = re.compile(r"(?:哪里|哪儿)(?:没|不|出|卡|错|弄|搞|写|改|分|对|是|有)")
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
# 摘要开头的 node 范围前缀（"1070-1072：" / "390-395："），是卡片自身编号，
# 不能当内容数字喂进 number 扫描（否则 df≈0 的编号 idf 极高，制造假命中）。
_NODE_RANGE_PREFIX_RE = re.compile(r"^\s*\d+\s*[-—–~]\s*\d+\s*[:：]\s*")
# 时间跨度词（这一年/过去一年/一整年）= 时间范围，非内容关键词。
# 「一年」经 normalize_cn_number →「1年」→ 被 _AMOUNT_RE 当「数字+年」提成格式词，
# 而 DF 不统计格式词 → df 恒 0 → 拿满 idf 污染评分。检索前剥离。
_YEAR_SPAN_RE = re.compile(r"(?:这一整年|过去一年|这一年|一整年|近一年)")
_BOOK_RE = re.compile(r"《([^》]{1,40})》")
_LOC_SUFFIX_RE = re.compile(r"[\u4e00-\u9fff]{2,6}?(?:市|省|区|县|路|街|道|镇|村|山|湖|海|江|河|岛|园|寺|馆|桥|站|城|州)$")


def _resolve_stopwords(config: dict | None) -> frozenset[str]:
    mm = (config or {}).get("memory_match", {}) or {}
    extra = mm.get("stopwords")
    if isinstance(extra, (list, tuple, set)):
        return _DEFAULT_STOPWORDS | {str(w).strip() for w in extra if str(w).strip()}
    return _DEFAULT_STOPWORDS


def _year_span_enabled(config: dict | None) -> bool:
    return bool(((config or {}).get("surfacing") or {}).get("year_span_strip", True))


def _bigram_enabled(config: dict | None) -> bool:
    return bool(((config or {}).get("surfacing") or {}).get("bigram_enabled", True))


# ── POS-tag tokenization (tokenize=pos) ─────────────────────
# Filter by ICTCLAS part-of-speech instead of a raw len<2 cutoff.
# Keep: nouns / verbs / adjectives / idioms / unknown (content words,
#       including single-char verbs like 跑/退/烧).
# Drop: pronouns / numerals-measure / aux / conj / prep / particles /
#       adverbs / locality / time words (pure structural noise).
_POS_DROP: frozenset[str] = frozenset({
    "r",   # pronoun
    "m",   # numeral (jieba tags 月/圈/个 as m)
    "q",   # measure word
    "c",   # conjunction
    "p",   # preposition
    "u", "uj", "ul", "ud", "ug", "uv", "uz", "us",  # auxiliary
    "y",   # modal particle
    "d",   # adverb
    "f",   # locality word (之前/之后/里面)
    "t",   # time word
    "s",   # space word
    "b",   # distinguishing word
    "e",   # interjection
    "o",   # onomatopoeia
    "h",   # prefix
    "k",   # suffix
    "w",   # punctuation
})


def resolve_tokenize(config: dict | None) -> str:
    """Tokenization strategy: 'len' = length cutoff (current), 'pos' = POS-tag.

    Env override EMBER_TOKENIZE=len|pos for A/B tests without touching config.
    """
    env = os.environ.get("EMBER_TOKENIZE", "").strip().lower()
    if env in ("len", "pos"):
        return env
    mm = (config or {}).get("memory_match", {}) or {}
    mode = str(mm.get("tokenize", "len")).strip().lower()
    return mode if mode in ("len", "pos") else "len"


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


# 中文月份词（时间索引预过滤）：十二月/九月份 → 12/9
_CN_MONTH_RE = re.compile(r"([一二三四五六七八九十]{1,3})月份?")


def parse_month_from_query(text: str) -> int | None:
    """从 query 解析月份意图（十二月/9月/二月份 → 1..12）。None=无明确月份。

    时间索引预过滤用：时序题「十二月年糕怎么了」→ 12，据此把检索卡池
    收窄到该月份的卡，避免时间无关卡靠关键词误命中。
    """
    remaining = (text or "").strip()
    # 阿拉伯数字月份：12月 / 9月份 / 2月
    m = re.search(r"(\d{1,2})\s*月", remaining)
    if m:
        mm = int(m.group(1))
        if 1 <= mm <= 12:
            return mm
    # 中文月份：十二月 / 九月份 / 二月份（贪婪匹配「十二」优先于「二」）
    m = _CN_MONTH_RE.search(remaining)
    if m:
        mm = _cn_number_to_int(m.group(1))
        if 1 <= mm <= 12:
            return mm
    return None


def turn_month_from_id(turn_id: str | None) -> int | None:
    """从 turn_id 提取月份（1..12）。格式 Test/TestYYYYMMDD-HHMM-SEQ-RSRV。"""
    m = re.search(r"\d{4}(\d{2})\d{2}", turn_id or "")
    return int(m.group(1)) if m else None


# ── 年维度时间短语 → 月份区间（闭区间 [lo, hi]，1-based）─────────────────────────
# 泛用中文时间表达映射，两层：
#   1) 专有融合词（年初/年中/年底/上半年/下半年/季度…）：可独立成立，直接给区间。
#   2) 年范围词（今年/本年/这一年）+ 位置副词（一开始/刚开始/年底…）：
#      需两者同时出现才成立——「一开始」本身不是年维度专属词，单独不触发。
# 顺序敏感：专有融合词优先；「今年底」会被「年底」子串命中 → 归年末区间。
_TIME_RANGE_PHRASES: list[tuple[re.Pattern, tuple[int, int]]] = [
    (re.compile(r"上半年"), (1, 6)),
    (re.compile(r"下半年"), (7, 12)),
    (re.compile(r"第一(?:个)?季度|一季度"), (1, 3)),
    (re.compile(r"第二(?:个)?季度|二季度"), (4, 6)),
    (re.compile(r"第三(?:个)?季度|三季度"), (7, 9)),
    (re.compile(r"第四(?:个)?季度|四季度"), (10, 12)),
    (re.compile(r"年初|年头|开年"), (1, 3)),
    (re.compile(r"年中"), (5, 8)),
    (re.compile(r"年底|年末|年终|年尾|岁末"), (10, 12)),
]
_YEAR_SCOPE_RE = re.compile(r"今年|本年|这一年|那一年")
_YEAR_START_POS_RE = re.compile(r"一开始|刚开始|起初|最初|开头|一开头")
_YEAR_END_POS_RE = re.compile(r"到最后|收尾|尾声|快结束")


def parse_month_range_from_query(text: str) -> tuple[int, int] | None:
    """从 query 解析时间意图 → 月份区间（1..12 闭区间）。None = 无明确时间约束。

    时序/事实题的时间索引预过滤用。相较 parse_month_from_query（仅单月），
    本函数覆盖年维度表达：年初/年中/年底/上半年/下半年/季度，以及
    「今年 + 一开始/刚开始」类组合（今年一开始 → (1,3)）。
    最后回退到单月「X月/X月份」→ (X, X)。
    """
    remaining = (text or "").strip()
    if not remaining:
        return None
    # 1) 专有融合词（可独立成立）
    for pat, rng in _TIME_RANGE_PHRASES:
        if pat.search(remaining):
            return rng
    # 2) 年范围词 + 位置副词（需同时出现）
    if _YEAR_SCOPE_RE.search(remaining):
        if _YEAR_START_POS_RE.search(remaining):
            return (1, 3)
        if _YEAR_END_POS_RE.search(remaining):
            return (10, 12)
    # 3) 单月回退
    m = parse_month_from_query(remaining)
    if m is not None:
        return (m, m)
    return None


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
    # 数量意图：显式「数字+单位」（3次/10分钟）或疑问数量词（多少/钱/多长/多重）。
    # 裸「几」已从 _TRIGGER_NUMBER 移除，避免「几次/几个」误触发卡片数字扫描。
    out["number"] = any(w in q_no_clock for w in _TRIGGER_NUMBER) or bool(_AMOUNT_RE.search(q_no_clock))
    loc_hit = any(w in q for w in _TRIGGER_LOCATION)
    if loc_hit and _LOC_EXCLUDE_RE.search(q):
        loc_hit = False  # 「哪里没弄懂/哪儿不对劲」= 哪一部分，非地点疑问
    out["location"] = loc_hit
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
        # 剥除摘要开头的 node 范围前缀（卡片自身编号，非内容数字）
        buf = _NODE_RANGE_PREFIX_RE.sub("", buf, count=1)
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


# bigram 虚词/结构字：滑窗切出的碎片若含这些字，多为跨词边界或含虚词的噪声
# （上的/些事/砚这/样的），df 恒 0 被当稀有词打满 idf。
_BIGRAM_STOP_CHARS: frozenset[str] = frozenset(
    "的了是在和也都就还更会能很太最要又只才总被把对从到上下里外这那"
    "着你他她它们来去得过给让吗吧呢啊些样事件哪什么怎几"
    "或且并而但则与及因若"
)


def extract_bigrams(text: str, *, config: dict | None = None) -> list[str]:
    """2-char sliding windows for Chinese substring recall (e.g. 编程→软件编程).

    bigram_func_filter=True 时丢弃含虚词/结构字的碎片（上的/些事/砚这）——
    它们是跨词边界滑窗噪声，df 恒 0 会被当稀有词打满 idf。
    """
    q = (text or "").strip()
    filter_func = bool(((config or {}).get("surfacing") or {}).get("bigram_func_filter", True))
    out: list[str] = []
    seen: set[str] = set()
    for i in range(max(0, len(q) - 1)):
        gram = q[i : i + 2]
        if re.fullmatch(r"[\u4e00-\u9fff]{2}", gram) and gram not in seen:
            if filter_func and (gram[0] in _BIGRAM_STOP_CHARS or gram[1] in _BIGRAM_STOP_CHARS):
                continue
            seen.add(gram)
            out.append(gram)
    return out


# ── 排除（否定）意图检测：除了 X（以外/之外/外）─────────────────────────────
# 结构化排除：X 是「不要的内容」，不是「要的内容」。识别后 X 不得作为正向关键词，
# 并对「以 X 为主体」的卡降权（精判 = X 出现在卡片标题才算主体，正文命中不降权）。
_EXCLUSION_MARKERS: tuple[str, ...] = ("除了", "除开", "除去", "抛开", "抛掉", "除")
_EXCLUSION_POSTFIXES: tuple[str, ...] = ("以外", "之外", "外")
# 「除」单字歧义黑名单：除夕/除法/除非 不是排除意图（「除掉/除开/除去」已在上表）。
_EXCLUSION_BARE_BLOCK: frozenset[str] = frozenset({"非", "法", "夕", "掉", "开", "去"})
# X 的结束边界：后置词 / 谓词/疑问停止字 / 人称代词（除了X她/他还…= X 结束于人称前）/ 标点。
_EXCLUSION_HEAD_STOP: frozenset[str] = frozenset(
    "还又都也仍再是在有什怎么如何为何哪些为啥谁几多少担心想考虑计划准备要做会能应该从对"
    "我你他她它您咱俺"
)
# 多排除项分隔符（除了A、B以外 → A、B）；人称代词项丢弃（人称不是可排除的内容主题）。
_EXCLUSION_SPLIT_RE = re.compile(r"[、，,和与跟/]")
_EXCLUSION_PERSON: frozenset[str] = frozenset({
    "我", "你", "他", "她", "它", "您", "我们", "你们", "他们", "她们", "它们",
    "大家", "自己", "咱", "俺",
})


def _exclusion_head(rest: str, postfixes: tuple[str, ...]) -> str:
    """从「除了」后的内容提取被排除项 X。

    X 结束于：后置词（以外/之外/外）、谓词/疑问停止字、或文本末尾。
    """
    rest = (rest or "").strip()
    if not rest:
        return ""
    end = len(rest)
    for pf in postfixes:  # 后置词位置（长词优先）
        j = rest.find(pf)
        if 0 <= j < end:
            end = j
    for i, ch in enumerate(rest):  # 谓词/疑问停止字（后置词之前）
        if i >= end:
            break
        if ch in _EXCLUSION_HEAD_STOP:
            # 否定修饰（还没/还不/也不）：不是谓词/疑问起点，继续向后找真正边界
            if i + 1 < len(rest) and rest[i + 1] in "没不":
                continue
            end = i
            break
    term = rest[:end].strip()
    term = re.sub(r"^[的了那这]+", "", term)
    term = re.sub(r"[的了]+$", "", term)
    return term


def detect_exclusion(query: str, config: dict | None = None) -> dict | None:
    """检测「除了 X（以外/之外/外）」排除意图。None = 无排除意图。

    返回 {"terms": [...], "raw": ...}；terms 为被排除项（已去人称、可空）。
    识别规则（触发层，屏蔽/切词前调用，零侵入：无排除时返回 None 走现有逻辑）：
    - 前置形式：除了/除开/除去/抛开/抛掉/除 + X + 可选后置词（以外/之外/外）。
    - 裸后缀形式：X + 以外/之外（无前置标记，如「科研之外担心什么」）。
    - 误触发防护：除夕/除法/除非 → None；人称代词 X → 丢弃（terms 空 → None）。
    """
    sf = (config or {}).get("surfacing") or {}
    if not bool(sf.get("exclusion_enabled", True)):
        return None
    q = (query or "").strip()
    if not q:
        return None

    # 前置标记形式（严格更小的位置才更新，保证「除了」优先于「除」）
    m_idx, m_len = -1, 0
    for mk in _EXCLUSION_MARKERS:
        i = q.find(mk)
        if i >= 0 and (m_idx < 0 or i < m_idx):
            if mk == "除" and q[i + 1:i + 2] in _EXCLUSION_BARE_BLOCK:
                continue
            m_idx, m_len = i, len(mk)

    if m_idx >= 0:
        term = _exclusion_head(q[m_idx + m_len:], _EXCLUSION_POSTFIXES)
    else:
        # 裸后缀形式：X以外 / X之外（无前置标记）
        term = ""
        for pf in ("以外", "之外"):
            i = q.find(pf)
            if i > 0:
                m = re.search(r"[\u4e00-\u9fffA-Za-z0-9《》·\-]{1,12}$", q[:i])
                term = m.group(0) if m else ""
                if term:
                    break

    if not term:
        return None
    terms = [p.strip() for p in _EXCLUSION_SPLIT_RE.split(term) if p.strip()]
    terms = [p for p in terms if p not in _EXCLUSION_PERSON]
    if not terms:
        return None
    return {"terms": terms, "raw": term}


def normalize_person_refs(text: str, config: dict | None = None) -> str:
    """「我」→ 用户名（未配置 profile_name 时统一为「用户」）。

    查询侧与卡侧共用同一替换，保证指代一致命中：
    query「我叫什么」→「用户叫什么」，卡面「我叫予安」→「用户叫予安」。
    仅替换单字「我」（指代用户本人）；「我们」等复数不受影响。
    """
    mm_cfg = (config or {}).get("memory_match", {}) or {}
    me_word = (str(mm_cfg.get("profile_name") or "").strip()) or "用户"
    return re.sub(r"我(?!们)", me_word, text or "")


_CN_DIGIT: dict[str, int] = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}

# 中文数字 + 度量单位的组合（排除 万/千/百，避免「一百」被拆成「1百」）
_CN_MEASURE_RE = re.compile(
    r"([零一二两三四五六七八九十百千万]+)"
    r"(千米|公里|公斤|块钱|个月|小时|分钟|米|斤|克|岁|次|天|周|月|年|人|个|台|张|条|杯|碗|份|首|部|本|只|辆|套|盒|瓶|包|件|双|层|间|家|座|栋|元|块)"
)


def _cn_number_to_int(s: str) -> int:
    """中文数字串 → 整数（十→10，十五→15，二十三→23，一百二十→120）。"""
    total = 0
    section = 0
    number = 0
    for ch in s:
        if ch in _CN_DIGIT:
            number = _CN_DIGIT[ch]
        elif ch == "十":
            section += (number if number else 1) * 10
            number = 0
        elif ch == "百":
            section += (number if number else 1) * 100
            number = 0
        elif ch == "千":
            section += (number if number else 1) * 1000
            number = 0
        elif ch == "万":
            total = (total + section + number) * 10000
            section = 0
            number = 0
    return total + section + number


def normalize_cn_number(text: str) -> str:
    """中文数字+单位 → 阿拉伯数字+单位（仅检索匹配副本，不改落盘原文）。

    例：十公里→10公里，十五公里→15公里，一小时→1小时，十八岁→18岁。
    只转「中文数字紧跟度量单位」的组合，不转「十分/一定/万一」等非数字用法。
    """
    def _repl(m: re.Match) -> str:
        return str(_cn_number_to_int(m.group(1))) + m.group(2)

    return _CN_MEASURE_RE.sub(_repl, text or "")


_CJK_CACHE: dict[tuple, list[str]] = {}
_CJK_CACHE_MAX = 20000


def cjk_tokens(text: str, *, config: dict | None = None, stop: frozenset[str] | None = None) -> list[str]:
    """Split CJK text into retrieval tokens (dedup, order preserved).

    Shared by query extraction and card DF so both sides use identical
    segmentation + filtering. Cached by (mode, text, stop) — posseg is slow
    and the same card/query text is rescored many times per eval.

    tokenize=len: jieba.cut, keep all CJK tokens (single-char included here;
                  callers apply len>=2 when needed). Also splits glued "X是".
    tokenize=pos: jieba.posseg, drop _POS_DROP tags (pronoun/measure/aux/etc.)
                  and stopwords; single-char content words (跑/退/猫) are kept.
    """
    q = (text or "").strip()
    if not q:
        return []
    stop = stop if stop is not None else _resolve_stopwords(config)
    key = (resolve_tokenize(config), q, stop)
    if key in _CJK_CACHE:
        return list(_CJK_CACHE[key])

    out: list[str] = []
    seen: set[str] = set()
    if not _ensure_jieba():
        for tok in CJK_TOKEN_RE.findall(q):
            if tok not in seen:
                seen.add(tok)
                out.append(tok)
    else:
        import jieba
        if resolve_tokenize(config) == "pos":
            import jieba.posseg as pseg
            for word, flag in pseg.cut(q):
                word = word.strip()
                if not word or not re.match(r"[\u4e00-\u9fff]", word):
                    continue
                if word in stop:
                    continue
                # 词性过滤只对单字生效：双字及以上默认保留（posseg 对口语/低频词的
                # 词性标注不可靠，如「相处」被标 d、「稳定」被标 a 会误伤实义词）。
                # 单字量词/代词/助词（月/个/我/的）才靠词性丢弃。
                if len(word) == 1 and flag in _POS_DROP:
                    continue
                if word in seen:
                    continue
                seen.add(word)
                out.append(word)
        else:
            for tok in jieba.cut(q):
                tok = tok.strip()
                if not tok or not re.match(r"[\u4e00-\u9fff]", tok):
                    continue
                # 「X是」粘连拆分（jieba 把未登录人名+系动词黏成一个词，如「赵启是」）
                if len(tok) >= 3 and tok.endswith("是") and re.match(r"[\u4e00-\u9fff]{2,}是$", tok):
                    head = tok[:-1]
                    if head not in seen:
                        seen.add(head)
                        out.append(head)
                    if "是" not in seen and "是" not in stop:
                        seen.add("是")
                        out.append("是")
                    continue
                if tok in seen:
                    continue
                seen.add(tok)
                out.append(tok)

    if len(_CJK_CACHE) >= _CJK_CACHE_MAX:
        _CJK_CACHE.clear()
    _CJK_CACHE[key] = out
    return list(out)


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

    # ── 时间跨度词剥离（这一年/过去一年 = 时间范围，非内容关键词）──
    # 与月份词同源处理：月份走时间索引预过滤，跨度=整年则无需过滤（全卡都在年内），
    # 关键是别让「一年」→「1年」进格式词拿满 idf 污染评分。
    if _year_span_enabled(config):
        q = _YEAR_SPAN_RE.sub(" ", q)

    # ── 中文数字→阿拉伯（切词前，检索副本）：「十公里」→「10公里」，两侧一致才能命中 ──
    q = normalize_cn_number(q)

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

    # ── 分词层：共享 cjk_tokens（pos/len 两种策略，已去重+过滤 stop/词性）──
    stop = _resolve_stopwords(config)
    for tok in cjk_tokens(q, config=config, stop=stop):
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    # bigram 仅 fuzzy 路径追加（自动 surfacing/评测用 exact 模式，不叠加 bigram，
    # 故 bigram_enabled/bigram_func_filter 对 exact 检索无影响）。
    if fuzzy and _bigram_enabled(config):
        for gram in extract_bigrams(q, config=config):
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

        # 英文/数字 token：与 query 侧 ASCII_TOKEN_RE 对齐（lower，不区分大小写）
        for tok in ASCII_TOKEN_RE.findall(body):
            low = tok.lower()
            if low not in seen:
                seen.add(low)
                df[low] = df.get(low, 0) + 1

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
