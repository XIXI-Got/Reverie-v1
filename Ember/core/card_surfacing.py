# ============================================================
# Module: Card-based surfacing (card_surfacing.py)
# v3: memory cards + label index → narrative / timeline-tail context.
# Policy engine: surface_with_policy(). Pipeline map: docs/surfacing_pipeline.md
# Scorers: _score_card, _score_card_title_labels (see chain_surfacing QueryIntent).
# ============================================================
from __future__ import annotations

import logging
import math
import re
from typing import Any

from card_store import CardStore, LabelIndexStore
from chain_store import ChainStore
from memory_scope import card_in_project_scope, card_in_scope, scope_group_ids_from_config
from memory_match import (
    cjk_tokens,
    expand_keywords,
    keywords_for_search,
    resolve_surfacing_match_mode,
    resolve_tokenize,
    text_matches_query,
    card_format_tokens,
    card_location_tokens,
    query_format_scan,
    normalize_person_refs,
    normalize_cn_number,
    parse_month_range_from_query,
    detect_exclusion,
    _resolve_stopwords,
)
from ref_resolver import extract_ref_mentions, normalize_ref_slug
from live_card_annotate import card_retrievable

logger = logging.getLogger("reverie.card_surfacing")


def _cards_cfg(config: dict) -> dict:
    return config.get("cards", {}) or {}


class _SubstrDF:
    """子串口径文档频率（惰性 + 缓存）。

    与评分侧 ``kw in searchable`` 完全同源，替代旧 jieba 词条 DF：
    jieba 会把复合词/人名切碎（王教授→王+教授、换粮→换+粮、苏晚→苏+晚），
    导致「完整词」在词条 DF 表里 df≈0，而评分侧用子串命中它们 → idf 虚高、
    无关卡被顶到高位。这里改为对任意 kw 统计「子串出现在多少张卡的检索面」。
    """
    __slots__ = ("_searchables", "_cache", "_ndocs")

    def __init__(self, cards: list[dict], config: dict | None = None):
        # 检索面与 _score_card 正文侧完全同源（含人称归一化 + 中文数字归一化）
        self._searchables = [
            normalize_person_refs(_card_searchable(c, config), config).lower()
            for c in cards
        ]
        self._ndocs = len(cards)
        self._cache: dict[str, int] = {}

    def get(self, kw: str, default: int = 0) -> int:
        kl = (kw or "").lower()
        if not kl:
            return default
        if kl not in self._cache:
            self._cache[kl] = sum(1 for s in self._searchables if kl in s)
        return self._cache.get(kl, default)

    def __len__(self) -> int:
        return self._ndocs


def _build_card_df(cards: list[dict], config: dict | None = None) -> _SubstrDF:
    """构建子串口径 DF（惰性）。文档 = 每张卡的检索面（title+summary+excerpt+labels+aliases）。

    与查询侧/评分侧共用同一「子串命中」口径，避免 jieba 切碎词导致的 df 错位。
    """
    return _SubstrDF(cards, config)


def _score_card_title_labels(card: dict, query: str, config: dict) -> int:
    q = (query or "").strip()
    if not q:
        return 0
    mode = resolve_surfacing_match_mode(config)
    score = 0
    title = (card.get("title") or "").strip()
    if title and text_matches_query(title, q, mode):
        score += 55
    for label in card.get("topic_labels") or []:
        if text_matches_query(str(label), q, mode):
            score += 40
    for alias in card.get("aliases") or []:
        if text_matches_query(str(alias), q, mode):
            score += 35
    ref = card.get("ref")
    if ref:
        slug = normalize_ref_slug(str(ref))
        for mention in extract_ref_mentions(q):
            if normalize_ref_slug(mention) == slug:
                score += 80
    return score


_NOUN_POS: frozenset[str] = frozenset({"nr", "ns", "nt", "nz", "n", "ng"})


def _is_noun_pos(word: str) -> bool:
    """posseg 词性是否名词性（人名 nr/地名 ns/机构 nt/专名 nz/普通名词 n）。"""
    if not word:
        return False
    try:
        import jieba.posseg as pseg
    except ImportError:
        return False
    for _w, flag in pseg.cut(word):
        if flag in _NOUN_POS:
            return True
    return False


def _subject_anchors(
    kws: list[str],
    df: _SubstrDF,
    n_docs: int,
    config: dict,
) -> list[str]:
    """query 高频名词 → 主题锚词（纯频度 + 词性驱动，不硬编码特定词）。

    高频词（年糕/沈砚/陆衍）在 IDF 里权重趋近 0，无法区分相关/不相关卡；
    但它们是最重要的主题约束——答案卡必须含这些锚词。不含锚词的卡
    （如「妈妈身体」卡 vs 问题里的「年糕」）在匹配阶段被后置惩罚。
    """
    sf_cfg = (config.get("surfacing") or {})
    if not bool(sf_cfg.get("subject_anchor_enabled", False)):
        return []
    ratio = float(sf_cfg.get("subject_anchor_df_ratio", 0.3))
    if not df or not n_docs:
        return []
    anchors: list[str] = []
    for kw in kws:
        if not kw or len(kw) < 2:
            continue
        if kw in anchors:
            continue
        if (df.get(kw.lower(), 0) / max(1, n_docs)) < ratio:
            continue
        if _is_noun_pos(kw):
            anchors.append(kw)
    return anchors


def _compound_substrings(word: str, min_len: int = 2) -> list[str]:
    """Enumerate contiguous substrings of a CJK word (length 2..len-1)."""
    w = (word or "").strip()
    n = len(w)
    res: list[str] = []
    seen: set[str] = set()
    for length in range(min_len, n):  # up to n-1 (full word already handled)
        for i in range(0, n - length + 1):
            s = w[i:i + length]
            if s not in seen:
                seen.add(s)
                res.append(s)
    return res


def _decompose_compound_kws(
    kws: list[str],
    df: _SubstrDF | None,
    config: dict,
) -> list[str]:
    """Compound-word substring decomposition.

    A glued query token (e.g. a full compound) does not substring-match a card
    that only contains one of its parts, so a card that holds "X" (but not the
    full compound "XY") is missed. When the full compound has df==0 (absent from
    every card's search face), enumerate its contiguous substrings and keep only
    those whose own df > 0 — this is the same substring口径 as the card-side
    ``kw in searchable`` match, so a cross-boundary pseudo-word whose superstring
    is df==0 is itself df==0 and gets filtered out. Purely frequency-driven.
    """
    if df is None:
        return kws
    sf = (config.get("surfacing") or {})
    if not bool(sf.get("compound_decompose_enabled", True)):
        return kws
    stop = _resolve_stopwords(config)
    out = list(kws)
    added: list[str] = []
    for kw in kws:
        if len(kw) < 3:
            continue
        if df.get(kw.lower(), 0) > 0:
            continue  # full compound exists in the corpus: leave it intact
        for s in _compound_substrings(kw):
            if s in stop:
                continue  # question/function word fragment: never a positive kw
            if df.get(s.lower(), 0) <= 0:
                continue  # sub-word is itself a pseudo-rare word: drop
            if s in out or s in added:
                continue
            added.append(s)
    out.extend(added)
    return out


def _time_filter_cards(cards: list[dict] | None, query: str, config: dict) -> list[dict] | None:
    """时间索引预过滤（检索函数内，surfacing.time_index_enabled 开关）。

    解析 query 时间意图 → 月份区间，过滤掉月份区间无交集的卡。
    卡无 month_min/month_max（老卡）时不筛，向后兼容。
    cards=None 原样返回（调用方未提供候选池，由 _search_pool 内部全量过滤）。
    """
    if cards is None:
        return None
    if not bool((config.get("surfacing") or {}).get("time_index_enabled", True)):
        return cards
    rng = parse_month_range_from_query(query)
    if rng is None:
        return cards
    lo, hi = rng
    allowed = set(range(lo, hi + 1))
    out = []
    for c in cards:
        mn = c.get("month_min")
        mx = c.get("month_max")
        if mn is None or mx is None:
            out.append(c)  # 无月份信息的卡不筛（老卡/未回填）
            continue
        if set(range(int(mn), int(mx) + 1)) & allowed:
            out.append(c)
    return out


def _score_card(card: dict, query: str, config: dict, *, augmented: str | None = None, df: _SubstrDF | None = None, n_docs: int | None = None) -> int:
    """Card scoring（标题词 IDF×title_mult + 正文词 IDF×body_mult；df=None 回退固定分）。

    规则（来自测试方 v2 指令 + 2026-08-15 参数扫描定稿）：
    - 标题整体子串命中（q in title，len(q)>=2）：+40
    - 标题每命中一个查询词：IDF×title_mult / 词（df=None 时固定 +15）
    - 正文（title/summary/excerpt(默认整段)/labels/aliases）每命中一个查询词：IDF×body_mult / 词
    - 正文整体子串命中（q in 正文）：+20（不受封顶约束；扫描实验峰值参数）
    - ref 命中 +80 保留
    - 单字查询（len(q)<2）跳过 q-in-title +40，只走逐词（防单字泛命中）
    - 重叠关系显式声明：q in title 与标题逐词**叠加**（不是 max）——
      初代用 `if text_matches_query(title,q): score += 55` 的布尔加分，把逐词循环短路成
      "整体命中与单词命中同分"，导致"睡眠调整"→"需求调整记录"式假阳性；禁止改回 max/短路。
    - 分词一致性：门控与评分共用同一次 kws（jieba_cut 一次），禁止各切一遍。
    """
    q = (query or "").strip()
    if not q:
        return 0
    mode = resolve_surfacing_match_mode(config)
    title = (card.get("title") or "").strip()
    # ── 人称归一化（查询侧+卡侧）：「我」→ 用户名（未配置时「用户」），两侧一致 ──
    q_norm = normalize_person_refs(q, config)
    title = normalize_person_refs(title, config)
    # 中文数字→阿拉伯（title 侧，与 query kws / 正文 searchable 一致）
    q_norm = normalize_cn_number(q_norm)
    title = normalize_cn_number(title)
    # ── 共用一次分词：评分循环与（调用方的）门控基于同一 kws ──
    kws = expand_keywords(keywords_for_search(q, mode, config=config), config)
    # 排除（否定）意图：被排除项 X 不得作为正向关键词（否则把纯 X 卡抬分，方向反了）
    exclusion = detect_exclusion(q, config)
    if exclusion and exclusion.get("terms"):
        ex_set = set(exclusion["terms"])
        kws = [kw for kw in kws if kw not in ex_set]
    # 复合词子串分解：整体 df=0 的长复合词拆成 df>0 的子词（科幻电影 → 科幻）
    kws = _decompose_compound_kws(kws, df, config)
    min_kw_len = 1 if resolve_tokenize(config) == "pos" else 2

    # ── 触发层卡侧命中（③ 格式索引 / 地点意图）：固定小加分，不进 IDF ──
    #   标题 +15/词，正文 +5/词，合计封顶 30。这些是辅助信号（日期/数字/地名），
    #   若走 IDF 会把 df≈0 的格式词/整句地名当稀有词打满 idf（→虚高到 1.0）。
    #   只在标注面（title+summary）提取，避免原始正文里 ID/时间戳的假数字。
    scan = query_format_scan(q, config)
    extra: list[str] = []
    if scan["date"] or scan["time"] or scan["number"] or scan["location"]:
        summary = (card.get("summary") or "").strip()
        if scan["date"] or scan["time"] or scan["number"]:
            tt, tb = card_format_tokens(
                title, summary,
                date=bool(scan["date"] and not scan["date_lits"]),
                time=bool(scan["time"] and not scan["time_lits"]),
                number=bool(scan["number"] and not scan["number_lits"]),
            )
            extra += tt + tb
        if scan["location"]:
            tt, tb = card_location_tokens(title, summary)
            extra += tt + tb

    score = 0

    # ── IDF 频度加权（纯频度驱动、可复现，不硬编码特定词）──
    sf_cfg = (config.get("surfacing") or {})
    idf_formula = str(sf_cfg.get("idf_formula", "classic")).strip().lower()
    if idf_formula not in ("bm25", "classic"):
        idf_formula = "classic"
    idf_title_mult = float(sf_cfg.get("idf_title_mult", 10.0) or 0)
    idf_body_mult = float(sf_cfg.get("idf_body_mult", 5.0) or 0)

    # ── 标题：整体子串 + 逐词（IDF×title_mult 或固定 +15）叠加 ──
    def _idf(kw: str) -> float:
        if not df:
            return 0.0
        # n = 文档（卡）总数；df 值 = 含该词的卡数。二者必须同源。
        n = n_docs if n_docs is not None else len(df)
        kw_df = df.get(kw.lower(), 0)
        if idf_formula == "classic":
            # 经典平滑 IDF：即使全库出现（df≈n）也有下限 +1，高频词仍残留权重
            return math.log((n + 1) / (kw_df + 1)) + 1
        # BM25 平滑 IDF（与 utils.BM25Index 同公式）：df≈n 的常见词 →≈0，
        # 稀有词 → 高权重。稀释高频、放大低频，纯频度驱动。
        return math.log((n - kw_df + 0.5) / (kw_df + 0.5) + 1.0)

    if title:
        title_l = title.lower()
        if len(q_norm) >= 2 and q_norm.lower() in title_l:
            score += 40  # 标题整体子串命中
        for kw in kws:
            if not kw or len(kw) < min_kw_len:
                continue
            if kw.lower() in title_l:
                score += int(round(_idf(kw) * idf_title_mult)) if df else 15  # 标题词 IDF×title_mult / 固定 +15

    # ── 正文：逐词（IDF×body_mult 或固定 +5封顶30）+ 整体子串 +20 ──
    searchable = normalize_person_refs(_card_searchable(card, config), config).lower()
    if df:
        body_score = 0.0
        for kw in kws:
            if not kw or len(kw) < min_kw_len:
                continue
            if kw.lower() in searchable:
                body_score += _idf(kw) * idf_body_mult  # 正文词 IDF×body_mult
        body_score = int(round(body_score))
    else:
        body_hits = sum(1 for kw in kws if kw and len(kw) >= min_kw_len and kw.lower() in searchable)
        body_score = min(body_hits * 5, 30)  # 正文逐词命中：+5/词，封顶 30
    # 正文整体子串命中：+20（不受封顶约束）
    if len(q_norm) >= 2 and q_norm.lower() in searchable:
        body_score += 20
    score += body_score

    # 格式/地点 token 固定加分（不进 IDF）：标题 +15/词，正文 +5/词，合计封顶 30
    if extra:
        extra_title = sum(1 for kw in extra if kw and kw.lower() in (title or "").lower())
        extra_body = sum(1 for kw in extra if kw and kw.lower() in searchable)
        score += min(extra_title * 15 + extra_body * 5, 30)

    # augmented 兜底：q 词全无命中时，扩展查询命中给基础分（旧行为保留）
    if score == 0 and augmented and augmented != q:
        aug_kws = expand_keywords(keywords_for_search(augmented, mode, config=config), config)
        if any(kw and len(kw) >= min_kw_len and kw.lower() in searchable for kw in aug_kws):
            score = max(score, 16)

    ref = card.get("ref")
    if ref:
        slug = normalize_ref_slug(str(ref))
        for mention in extract_ref_mentions(q):
            if normalize_ref_slug(mention) == slug:
                score += 80

    # ── 排除（否定）意图降权：X 出现在卡片标题（强主体信号）才降权 ──
    # 精判：正文命中 X 不降权（混题卡/顺带提及），只对「这张卡讲的就是 X」的卡降权，
    # 避免把「科研+年糕」这类混题卡误伤。
    if exclusion and exclusion.get("terms"):
        penalty = float(sf_cfg.get("exclusion_penalty", 0.5) or 0.5)
        if penalty < 1.0 and title and any(t in title for t in exclusion["terms"]):
            score = int(round(score * penalty))
    return score


_ROLE_PREFIX_RE = re.compile(r"\[(?:用户|助手)\]")


def _strip_role_prefix(text: str) -> str:
    """剥离对话前置 [用户]/[助手] 标记（仅正文格式噪音，标题摘要无此标记）。"""
    return _ROLE_PREFIX_RE.sub(" ", text or "")


def _card_searchable(card: dict, config: dict | None = None) -> str:
    # 检索面：title + summary + excerpt(+可选截断) + labels + aliases。
    # 默认检索整段 excerpt（0 = 不截断）；旧版固定截 1200 字会漏掉深埋在后段的
    # 关键词（B 类漏召回根因：重投@1206 / 提交@1312 / 胶片@2688 等）。可回退。
    cap = int(((config or {}).get("surfacing", {}) or {}).get("searchable_chars", 0) or 0)
    excerpt = _strip_role_prefix(card.get("excerpt") or "")
    if cap > 0:
        excerpt = excerpt[:cap]
    parts = [
        card.get("title") or "",
        card.get("summary") or "",
        excerpt,
    ]
    parts.extend(card.get("topic_labels") or [])
    parts.extend(card.get("aliases") or [])
    return normalize_cn_number("\n".join(str(p) for p in parts if p))


def _card_keyword_haystack(card: dict) -> str:
    """Full-card keyword find target (includes deep body beyond excerpt[:1200])."""
    parts = [
        card.get("title") or "",
        card.get("summary") or "",
        _strip_role_prefix(card.get("excerpt") or ""),
        _strip_role_prefix(card.get("content") or ""),
    ]
    parts.extend(card.get("topic_labels") or [])
    parts.extend(card.get("aliases") or [])
    return normalize_cn_number("\n".join(str(p) for p in parts if p))


def keyword_find_cards(
    cards: list[dict],
    query: str,
    *,
    limit: int = 8,
    config: dict | None = None,
) -> list[tuple[int, dict]]:
    """
    Ctrl+F-style reinforcement: substring keyword scan over full card text.
    Returns (boost_score, card) for cards that contain any query keyword.
    """
    q = (query or "").strip()
    if not q:
        return []
    mode = resolve_surfacing_match_mode(config) if config else "fuzzy"
    kws = [kw for kw in keywords_for_search(q, mode, config=config) if len(kw) >= 2]
    if not kws:
        kws = [q] if len(q) >= 2 else []
    if not kws:
        return []

    scored: list[tuple[int, dict]] = []
    for card in cards:
        hay = normalize_person_refs(_card_keyword_haystack(card), config).lower()
        if not hay:
            continue
        hits = 0
        for kw in kws:
            if kw.lower() in hay:
                hits += 1
        if hits <= 0:
            continue
        # Flat boost: enough to enter candidate pool, not dominate fuzzy title hits.
        boost = 18 + min(12, hits * 3)
        scored.append((boost, card))
    scored.sort(key=lambda x: (-x[0], str(x[1].get("id") or "")))
    return scored[:limit]


class CardSurfacing:
    def __init__(self, config: dict):
        self.config = config
        self.chains = ChainStore(config)
        self.cards = CardStore(config)
        self.labels = LabelIndexStore(config)
        # 预计算 DF（供 _score_card 的 IDF 加权）；n_docs = 文档（卡）总数，与 df 同源
        self._all_cards = self.cards.list_all()
        self._df: _SubstrDF = _build_card_df(self._all_cards, self.config)
        self._n_docs: int = len(self._all_cards)

    @property
    def enabled(self) -> bool:
        if not bool(_cards_cfg(self.config).get("enabled", True)):
            return False
        return bool(self.cards.list_ids())

    def _card_allowed(self, card: dict) -> bool:
        scope_ids = scope_group_ids_from_config(self.config)
        return (
            card_in_scope(card, scope_ids, chain_store=self.chains)
            and card_in_project_scope(card, self.config)
        )

    def _card_retrievable(self, card: dict) -> bool:
        """检索/呼吸只放行 done（或无状态）卡片 —— P0-2 标注状态机联动。"""
        return self._card_allowed(card) and card_retrievable(card)

    def _search_pool(self, pool: list[dict] | None, query: str = "") -> tuple[list[dict], _SubstrDF, int, set[str]]:
        """Candidate cards + DF + doc count. ``pool`` restricts to a cutoff / visible subset."""
        if pool is None:
            cards = [c for c in self.cards.list_all() if self._card_retrievable(c)]
        else:
            cards = [c for c in pool if self._card_retrievable(c)]
        filtered = _time_filter_cards(cards, query, self.config)
        if filtered is not cards:
            cards = filtered
            df = _build_card_df(cards, self.config)
            return cards, df, len(cards), {str(c.get("id") or "") for c in cards if c.get("id")}
        if pool is None:
            return cards, self._df, self._n_docs, {str(c.get("id") or "") for c in cards if c.get("id")}
        return cards, _build_card_df(cards, self.config), len(cards), {str(c.get("id") or "") for c in cards if c.get("id")}

    def matching_cards(
        self,
        query: str,
        *,
        augmented: str | None = None,
        limit: int = 8,
        pool: list[dict] | None = None,
    ) -> list[tuple[int, dict]]:
        q = (query or "").strip()
        if not q:
            return []
        scored: list[tuple[int, dict]] = []
        seen: set[str] = set()
        by_id: dict[str, tuple[int, dict]] = {}
        allowed, df, n_docs, allow_ids = self._search_pool(pool, q)
        by_card_id = {str(c.get("id")): c for c in allowed if c.get("id")}

        mode = resolve_surfacing_match_mode(self.config)
        # 主语锚定：query 高频名词 → 主题锚（一次性计算，逐卡复用）
        anchor_kws = expand_keywords(keywords_for_search(q, mode, config=self.config), self.config)
        anchors = _subject_anchors(anchor_kws, df, n_docs, self.config)
        anchor_penalty = float((self.config.get("surfacing") or {}).get("subject_anchor_penalty", 0.4) or 0)
        for label_doc in self.labels.list_all():
            name = label_doc.get("name") or ""
            if name and text_matches_query(name, q, mode):
                for cid in label_doc.get("card_ids") or []:
                    card = by_card_id.get(str(cid))
                    if (
                        card
                        and card.get("id") not in seen
                    ):
                        s = _score_card(card, q, self.config, augmented=augmented, df=df, n_docs=n_docs)
                        by_id[str(card["id"])] = (max(s, 35), card)
                        seen.add(card["id"])

        for card in allowed:
            cid = card.get("id")
            if not cid or cid in seen:
                continue
            s = _score_card(card, q, self.config, augmented=augmented, df=df, n_docs=n_docs)
            if s > 0:
                by_id[str(cid)] = (s, card)
                seen.add(cid)

        # Keyword-find reinforcement: full-body substring scan (Ctrl+F style).
        surf = self.config.get("surfacing", {}) or {}
        if bool(surf.get("keyword_find_enabled", True)):
            find_limit = max(limit, int(surf.get("keyword_find_max", 12) or 12))
            # 回顾意图（"之前"）→ 强化索引加深：全卡正文扫描上限拉高
            if query_format_scan(q, self.config)["retro"]:
                find_limit = max(find_limit, 20)
            for boost, card in keyword_find_cards(allowed, q, limit=find_limit, config=self.config):
                cid = str(card.get("id") or "")
                if not cid or cid not in allow_ids:
                    continue
                if cid in by_id:
                    prev, pc = by_id[cid]
                    # Mild bump when find confirms a deep-body hit.
                    by_id[cid] = (prev + min(10, boost // 2), pc) if boost > prev else (prev, pc)
                else:
                    by_id[cid] = (boost, card)

        # 主语锚定：不含任何锚词的卡 → 后置惩罚（稀释高频词的跨主体误配）
        if anchors and anchor_penalty > 0:
            for cid, (s, card) in list(by_id.items()):
                searchable = normalize_person_refs(_card_searchable(card, self.config), self.config).lower()
                if not any(a.lower() in searchable for a in anchors):
                    by_id[cid] = (int(round(s * anchor_penalty)), card)

        scored = list(by_id.values())

        def _sort_key(item: tuple[int, dict]) -> tuple:
            s, card = item
            span = int(card.get("node_end") or 0) - int(card.get("node_start") or 0)
            return (-s, span, int(card.get("timeline_order") or 0))

        scored.sort(key=_sort_key)
        return scored[:limit]

    def _timeline_sorted(self) -> list[dict]:
        cards = [
            c for c in self.cards.list_all()
            if self._card_allowed(c)
        ]
        cards.sort(
            key=lambda c: (
                int(c.get("timeline_order") or c.get("node_start") or 0),
                int(c.get("node_end") or 0),
            ),
        )
        return cards

    def timeline_tail_cards(self) -> list[dict]:
        cfg = _cards_cfg(self.config)
        count = max(1, int(cfg.get("timeline_tail_count", 1)))
        all_cards = self._timeline_sorted()
        if not all_cards:
            return []
        tail = all_cards[-count:]
        if bool(cfg.get("timeline_tail_include_prev", True)) and len(all_cards) > count:
            prev = all_cards[-(count + 1)]
            if prev.get("id") != tail[0].get("id"):
                tail = [prev] + tail
        return tail

    def _pull_context_cards(
        self,
        anchor: dict,
        match_score: int,
        query: str,
        *,
        pull_mode: str = "pinpoint",
    ) -> list[dict]:
        cfg = _cards_cfg(self.config)
        if pull_mode == "pinpoint":
            adjacent = max(0, int(cfg.get("adjacent_pull_intent", 0)))
        elif pull_mode == "retrospective":
            adjacent = max(0, int(cfg.get("adjacent_pull_retrospective", 1)))
        else:
            adjacent = max(0, int(cfg.get("adjacent_pull", 1)))
        full_on_strong = bool(cfg.get("full_chain_on_strong_match", True))
        strong_threshold = int(cfg.get("full_chain_match_score", 55))
        title_only = 0
        t = (anchor.get("title") or "").strip()
        if t and text_matches_query(t, query, resolve_surfacing_match_mode(self.config)):
            title_only = 55
        ref = anchor.get("ref")
        if ref:
            slug = normalize_ref_slug(str(ref))
            for mention in extract_ref_mentions(query):
                if normalize_ref_slug(mention) == slug:
                    title_only = max(title_only, 80)

        ref_only_full = bool(cfg.get("full_chain_ref_only", True))
        allow_full = title_only >= 80 if ref_only_full else (
            title_only >= 55 and match_score >= strong_threshold
        )
        if (
            pull_mode == "retrospective"
            and full_on_strong
            and allow_full
            and anchor.get("segment_group")
        ):
            group = self.cards.cards_in_group(str(anchor["segment_group"]))
            if len(group) > 1:
                return group

        ordered: list[dict] = []
        prevs: list[dict] = []
        cur = anchor
        for _ in range(adjacent):
            pid = cur.get("prev_card_id")
            if not pid:
                break
            prev = self.cards.get(str(pid))
            if not prev:
                break
            prevs.insert(0, prev)
            cur = prev
        ordered.extend(prevs)
        ordered.append(anchor)
        cur = anchor
        for _ in range(adjacent):
            nid = cur.get("next_card_id")
            if not nid:
                break
            nxt = self.cards.get(str(nid))
            if not nxt:
                break
            ordered.append(nxt)
            cur = nxt
        return ordered

    def _build_timeline_nodes(self, cards: list[dict]) -> list[dict]:
        nodes: list[dict] = []
        for card in cards:
            cid = str(card.get("chain_id") or "")
            chain = self.chains.get(cid) if cid else None
            title = card.get("title") or "记忆段"
            for idx in card.get("node_order") or []:
                node = None
                if chain:
                    node = next(
                        (n for n in (chain.get("nodes") or []) if int(n.get("index", 0)) == int(idx)),
                        None,
                    )
                preview = ""
                if node:
                    body = (node.get("content") or "").strip().replace("\n", " ")
                    preview = body[:180] + ("…" if len(body) > 180 else "")
                nodes.append({
                    "bucket_id": f"card:{card.get('id')}:node:{idx}",
                    "card_id": card.get("id"),
                    "chain_id": cid,
                    "node_index": int(idx),
                    "name": title,
                    "topic_name": title,
                    "preview": preview,
                })
        return nodes

    def _format_card_content(self, cards: list[dict], *, max_chars: int) -> str:
        parts: list[str] = []
        used = 0
        for card in cards:
            title = card.get("title") or "记忆段"
            summary = (card.get("summary") or "").strip()
            excerpt = (card.get("excerpt") or "").strip()
            body = excerpt if excerpt else summary
            block = f"（{title}）\n{body}"
            if used + len(block) > max_chars:
                remain = max_chars - used
                if remain > 120:
                    parts.append(block[:remain] + "…")
                break
            parts.append(block)
            used += len(block) + 4
        return "\n\n---\n\n".join(parts)

    def pack_narrative_resume(
        self,
        card: dict,
        *,
        match_score: float = 0.88,
    ) -> dict[str, Any]:
        """Memory thread: inject dialogue tail so the model continues the scene."""
        if not card:
            return {}
        excerpt = (card.get("excerpt") or "").strip()
        excerpt_tail = ("…" + excerpt[-2000:]) if len(excerpt) > 2000 else excerpt
        title = card.get("title") or "那段对话"
        summary = (card.get("summary") or "").strip()
        body = f"（{title}）\n{excerpt_tail}"
        timeline_nodes = self._build_timeline_nodes([card])
        idxs = [int(n["node_index"]) for n in timeline_nodes if n.get("node_index") is not None]
        nr = f"{min(idxs)}-{max(idxs)}" if idxs else (
            f"{card.get('node_start')}-{card.get('node_end')}"
        )
        return {
            "id": f"resume:{card.get('id')}",
            "card_id": card.get("id"),
            "card_ids": [card.get("id")],
            "segment_group": card.get("segment_group"),
            "name": title,
            "about": title,
            "content": body,
            "preview": (summary or excerpt[:200]),
            "retrieval_score": match_score,
            "chain_id": card.get("chain_id"),
            "anchor_node": int(card.get("node_end") or 0),
            "node_range": nr,
            "node_count": len(timeline_nodes),
            "timeline_nodes": timeline_nodes,
            "surface_mode": "narrative_resume",
            "extraction_sort": "narrative",
            "layer": 2,
            "project_id": card.get("project_id") or "",
            "memory_group_id": card.get("memory_group_id"),
        }

    def pack_hit(
        self,
        cards: list[dict],
        *,
        surface_mode: str = "narrative",
        match_score: float = 1.0,
        focus_card: dict | None = None,
    ) -> dict[str, Any]:
        if not cards:
            return {}
        anchor = focus_card or (cards[-1] if surface_mode == "timeline_tail" else cards[0])

        max_chars = int((self.config.get("chains") or {}).get("narrative_max_chars", 2400))
        text = self._format_card_content(cards, max_chars=max_chars)
        timeline_nodes = self._build_timeline_nodes(cards)
        idxs = [int(n["node_index"]) for n in timeline_nodes if n.get("node_index") is not None]
        cid = str(anchor.get("chain_id") or "")
        nr = f"{min(idxs)}-{max(idxs)}" if idxs else f"{anchor.get('node_start')}-{anchor.get('node_end')}"
        about = anchor.get("title") or "那段对话"
        labels = list(dict.fromkeys(
            lbl for c in cards for lbl in (c.get("topic_labels") or [])
        ))

        return {
            "id": f"card:{anchor.get('id')}:{nr}",
            "card_id": anchor.get("id"),
            "card_ids": [c.get("id") for c in cards if c.get("id")],
            "segment_group": anchor.get("segment_group"),
            "name": about,
            "about": about,
            "content": text,
            "preview": (anchor.get("summary") or text[:240]),
            "retrieval_score": match_score,
            "chain_id": cid or None,
            "chain_ids": list(dict.fromkeys(str(c.get("chain_id")) for c in cards if c.get("chain_id"))),
            "anchor_node": int(anchor.get("node_end") or 0),
            "node_range": nr,
            "node_count": len(timeline_nodes),
            "timeline_nodes": timeline_nodes,
            "topic_labels": labels,
            "ref_match": anchor.get("ref"),
            "vector_match": False,
            "surface_mode": surface_mode,
            "extraction_sort": "narrative",
            "layer": 2 if surface_mode in ("narrative", "retrospective", "continuity") else 1,
            "project_id": anchor.get("project_id") or "",
            "memory_group_id": anchor.get("memory_group_id"),
        }

    def _group_label(
        self,
        segment_group: str,
        cards: list[dict],
        *,
        topic_tail: dict | None = None,
    ) -> str:
        if topic_tail and topic_tail.get("title"):
            return str(topic_tail["title"])
        if cards:
            return cards[0].get("title") or "相关记忆"
        return segment_group.split(":")[-1] if ":" in segment_group else "记忆组"

    def _topic_tail_card(
        self,
        group_cards: list[dict],
        focus_card: dict | None,
    ) -> dict:
        """本话题尾端最近 1 卡：优先命中焦点，否则时间线末段。"""
        if not group_cards:
            return focus_card or {}
        focus_id = str((focus_card or {}).get("id") or "")
        if focus_id and any(str(c.get("id") or "") == focus_id for c in group_cards):
            return focus_card  # type: ignore[return-value]
        return group_cards[-1]

    def build_emotion_line(self, cards: list[dict], query: str) -> str:
        from surface_state import wants_emotion_line
        if not wants_emotion_line(query):
            return ""
        notes: list[str] = []
        for card in cards:
            for beat in card.get("beats") or []:
                note = str(beat.get("note") or "").strip()
                if note:
                    notes.append(note)
            blob = f"{card.get('summary') or ''} {card.get('excerpt') or ''}".lower()
            if "i love u" in blob or "ilove" in blob.replace(" ", ""):
                notes.append("曾用编码或暗号等方式传过情感信号，气氛暧昧但克制。")
                break
        if not notes:
            return ""
        return notes[0][:200]

    def pack_group_layer1(
        self,
        group_cards: list[dict],
        segment_group: str,
        *,
        match_score: float = 0.75,
        layer2: bool = False,
        focus_card: dict | None = None,
        query: str = "",
    ) -> dict[str, Any]:
        if not group_cards:
            return {}
        group_cards = sorted(
            group_cards,
            key=lambda c: int(c.get("timeline_order") or c.get("node_start") or 0),
        )
        topic_tail = self._topic_tail_card(group_cards, focus_card)
        label = self._group_label(segment_group, group_cards, topic_tail=topic_tail)
        map_lines: list[str] = []
        for c in group_cards:
            sm = (c.get("summary") or "").strip()
            map_lines.append(
                f"· {c.get('title')}：{sm[:160]}{'…' if len(sm) > 160 else ''}"
            )
        tail_title = topic_tail.get("title") or label
        tail_sm = (topic_tail.get("summary") or "").strip()
        content = f"（{label}）\n" + "\n".join(map_lines)
        if tail_sm:
            content += f"\n\n（{tail_title}）\n{tail_sm}"
        if layer2:
            expand = focus_card if focus_card else topic_tail
            excerpt = (expand.get("excerpt") or "")[:2000]
            if excerpt:
                expand_title = expand.get("title") or tail_title
                content += f"\n\n（{expand_title}）\n{excerpt}"
        timeline_nodes = self._build_timeline_nodes(group_cards)
        idxs = [int(n["node_index"]) for n in timeline_nodes if n.get("node_index") is not None]

        return {
            "id": f"group:{segment_group}",
            "card_id": topic_tail.get("id"),
            "card_ids": [c.get("id") for c in group_cards if c.get("id")],
            "segment_group": segment_group,
            "name": f"记忆组·{label}",
            "about": label,
            "content": content,
            "preview": f"记忆组·{label}（{len(group_cards)}段）",
            "retrieval_score": match_score,
            "chain_id": topic_tail.get("chain_id"),
            "anchor_node": int(topic_tail.get("node_end") or 0),
            "node_range": f"{min(idxs)}-{max(idxs)}" if idxs else "",
            "node_count": len(timeline_nodes),
            "timeline_nodes": timeline_nodes,
            "surface_mode": "group",
            "extraction_sort": "narrative",
            "layer": 2 if layer2 else 1,
            "project_id": topic_tail.get("project_id") or "",
            "memory_group_id": topic_tail.get("memory_group_id"),
        }

    def surface_with_policy(
        self,
        query: str,
        *,
        augmented: str | None = None,
        continuity: dict | None = None,
        is_continuation: bool = False,
        is_greeting: bool = False,
        surface_state: dict | None = None,
        message_count: int = 0,
    ) -> dict[str, Any]:
        """
        Returns {hits, show_popup, new_state, clear_state}.
        """
        empty = {"hits": [], "show_popup": False, "new_state": None, "clear_state": False}
        if not self.enabled:
            return empty

        session = (self.config.get("surfacing_session") or {})
        topic_mode = str(session.get("topic_mode") or "neutral")
        if topic_mode == "fresh_page":
            return empty

        from chain_surfacing import (
            QueryIntent,
            is_continuation_query,
            is_retrospective_query,
            surface_pull_mode,
        )
        from surface_state import (
            build_state_from_hit,
            extract_topic_keys,
            pick_fuzzy_group,
            refresh_state_turn,
            topic_still_active,
            topic_switch_detected,
            wants_layer2,
        )

        cont = continuity or {}
        state = surface_state or {}
        cfg = _cards_cfg(self.config)
        layer2 = wants_layer2(query)
        switch_min = int(cfg.get("topic_switch_min_score", 18))
        qi = QueryIntent.from_dict(session.get("query_intent"))

        def _is_continuation() -> bool:
            if qi is not None:
                return qi.continuation
            return is_continuation_query(query, self.config)

        def _is_retrospective() -> bool:
            if qi is not None:
                return qi.retrospective
            return is_retrospective_query(query, self.config)

        if is_greeting and not cont and not state:
            if bool(cfg.get("timeline_tail_on_greeting", True)):
                hits = self.timeline_tail_hits()
                if hits:
                    return {
                        "hits": hits,
                        "show_popup": True,
                        "new_state": None,
                        "clear_state": True,
                    }
            return empty

        scored = self.matching_cards(query, augmented=None)
        if not scored and augmented and augmented != query:
            scored = self.matching_cards(augmented)

        if scored and (is_continuation or _is_continuation()):
            anchor_peek = scored[0][1]
            if _score_card_title_labels(anchor_peek, query, self.config) < 30:
                scored = []

        topic_keys = extract_topic_keys(query, config=self.config)
        if topic_mode == "memory_thread" and scored and int(scored[0][0]) > 0:
            score, anchor = scored[0]
            if _score_card_title_labels(anchor, query, self.config) >= 28:
                hit = self.pack_narrative_resume(
                    anchor,
                    match_score=min(1.0, max(int(score), 28) / 60.0),
                )
                if hit:
                    emotion = self.build_emotion_line([anchor], query)
                    compact = hit["content"]
                    if emotion:
                        compact += f"\n\n【情感线索】{emotion}"
                        hit["emotion_line"] = emotion
                    new_state = build_state_from_hit(
                        hit,
                        message_count=message_count,
                        topic_keys=topic_keys,
                        layer1_compact=compact,
                        emotion_line=emotion,
                    )
                    return {
                        "hits": [hit],
                        "show_popup": True,
                        "new_state": new_state,
                        "clear_state": False,
                    }

        if layer2 and state and state.get("mode") == "group" and topic_still_active(
            state, query, message_count, cont, scored, self.config,
        ):
            group_cards = [
                self.cards.get(str(cid))
                for cid in (state.get("card_ids") or [])
            ]
            group_cards = [c for c in group_cards if c]
            if group_cards:
                focus = scored[0][1] if scored else group_cards[-1]
                hit = self.pack_group_layer1(
                    group_cards,
                    str(state.get("segment_group") or "group"),
                    match_score=0.85,
                    layer2=True,
                    focus_card=focus,
                    query=query,
                )
                if hit:
                    emotion = self.build_emotion_line(group_cards, query)
                    compact = hit["content"]
                    new_state = build_state_from_hit(
                        hit,
                        message_count=message_count,
                        topic_keys=state.get("topic_keys") or extract_topic_keys(query, config=self.config),
                        layer1_compact=compact,
                        emotion_line=emotion,
                    )
                    return {
                        "hits": [hit],
                        "show_popup": True,
                        "new_state": new_state,
                        "clear_state": False,
                    }

        if state and topic_still_active(state, query, message_count, cont, scored, self.config):
            if not layer2 and not topic_switch_detected(state, scored, query, cont, self.config):
                from surface_state import wants_emotion_line

                emotion = str(state.get("emotion_line") or "")
                compact = str(state.get("layer1_compact") or "")
                if wants_emotion_line(query):
                    em_cards = [
                        self.cards.get(str(cid))
                        for cid in (state.get("card_ids") or [])
                    ]
                    em_cards = [c for c in em_cards if c]
                    fresh = self.build_emotion_line(em_cards, query) if em_cards else ""
                    if fresh:
                        emotion = fresh
                        if "【情感线索】" not in compact:
                            compact = f"{compact}\n\n【情感线索】{emotion}"
                hit = {
                    "id": f"persist:{state.get('card_id') or state.get('segment_group')}",
                    "card_id": state.get("card_id"),
                    "card_ids": state.get("card_ids") or [],
                    "segment_group": state.get("segment_group"),
                    "name": state.get("about") or "相关记忆",
                    "about": state.get("about"),
                    "content": compact,
                    "preview": (state.get("about") or "")[:200],
                    "retrieval_score": 0.7,
                    "surface_mode": "persisted",
                    "extraction_sort": "narrative",
                    "layer": 1,
                    "emotion_line": emotion,
                }
                new_state = refresh_state_turn(state, message_count, silent=True)
                if emotion:
                    new_state["emotion_line"] = emotion
                return {
                    "hits": [hit],
                    "show_popup": False,
                    "new_state": new_state,
                    "clear_state": False,
                }

        if topic_switch_detected(state, scored, query, cont, self.config):
            state = {}

        fuzzy = pick_fuzzy_group(scored, self.config) if scored else None

        if fuzzy and not layer2 and topic_mode != "memory_thread":
            group_key, group_cards = fuzzy
            focus = scored[0][1] if scored else None
            hit = self.pack_group_layer1(
                group_cards,
                group_key,
                match_score=min(1.0, (scored[0][0] if scored else 28) / 60.0),
                layer2=False,
                focus_card=focus,
                query=query,
            )
            if hit:
                emotion = self.build_emotion_line(group_cards, query)
                compact = hit["content"]
                if emotion:
                    compact += f"\n\n【情感线索】{emotion}"
                new_state = build_state_from_hit(
                    hit,
                    message_count=message_count,
                    topic_keys=topic_keys,
                    layer1_compact=compact,
                    emotion_line=emotion,
                )
                if emotion:
                    hit["emotion_line"] = emotion
                return {
                    "hits": [hit],
                    "show_popup": True,
                    "new_state": new_state,
                    "clear_state": False,
                }

        if fuzzy and layer2:
            group_key, group_cards = fuzzy
            focus = scored[0][1] if scored else group_cards[-1]
            hit = self.pack_group_layer1(
                group_cards,
                group_key,
                match_score=0.82,
                layer2=True,
                focus_card=focus,
                query=query,
            )
            if hit:
                emotion = self.build_emotion_line(group_cards, query)
                compact = hit["content"]
                new_state = build_state_from_hit(
                    hit,
                    message_count=message_count,
                    topic_keys=topic_keys,
                    layer1_compact=compact,
                    emotion_line=emotion,
                )
                return {
                    "hits": [hit],
                    "show_popup": True,
                    "new_state": new_state,
                    "clear_state": False,
                }

        if scored and int(scored[0][0]) > 0:
            score, anchor = scored[0]
            cont_card = str(cont.get("card_id") or "")
            new_card = str(anchor.get("id") or "")
            label_hit = _score_card_title_labels(anchor, query, self.config) >= 30
            if cont_card and new_card and cont_card != new_card:
                take_new = int(score) >= 12 or label_hit
            else:
                take_new = int(score) >= switch_min or label_hit
            if take_new:
                resume_explicit = (
                    topic_mode == "memory_thread"
                    and bool(_cards_cfg(self.config).get("narrative_resume_on_explicit_memory", True))
                    and label_hit
                )
                pulled: list[dict] = [anchor]
                if resume_explicit:
                    hit = self.pack_narrative_resume(
                        anchor,
                        match_score=min(1.0, max(score, 28) / 60.0),
                    )
                else:
                    pull_mode = "retrospective" if _is_retrospective() else surface_pull_mode(query, self.config)
                    if layer2:
                        pull_mode = "adjacent" if pull_mode == "pinpoint" else pull_mode
                    pulled = self._pull_context_cards(
                        anchor, int(score), query, pull_mode=pull_mode,
                    )
                    mode = "retrospective" if _is_retrospective() else (
                        "continuity" if layer2 and _is_continuation() else "precise"
                    )
                    hit = self.pack_hit(
                        pulled,
                        surface_mode=mode if layer2 else "narrative",
                        match_score=min(1.0, max(score, 28) / 60.0),
                        focus_card=anchor,
                    )
                if hit:
                    if resume_explicit:
                        pass
                    elif layer2:
                        hit["layer"] = 2
                    else:
                        hit["layer"] = 1
                        compact_card = anchor
                        hit["content"] = (
                            f"（{compact_card.get('title')}）\n"
                            f"{(compact_card.get('summary') or '').strip()}"
                        )
                        hit["surface_mode"] = "precise"
                    emotion = self.build_emotion_line(pulled, query)
                    compact = hit["content"]
                    if emotion and not layer2:
                        compact += f"\n\n【情感线索】{emotion}"
                        hit["emotion_line"] = emotion
                    new_state = build_state_from_hit(
                        hit,
                        message_count=message_count,
                        topic_keys=topic_keys,
                        layer1_compact=compact,
                        emotion_line=emotion,
                    )
                    return {
                        "hits": [hit],
                        "show_popup": True,
                        "new_state": new_state,
                        "clear_state": False,
                    }

        use_continuity = (
            layer2
            and (is_continuation or _is_continuation())
            and cont.get("chain_id")
        )
        if use_continuity:
            cid = str(cont["chain_id"])
            end = int(cont.get("node_end") or 0)
            for card in self._timeline_sorted():
                if str(card.get("chain_id")) != cid:
                    continue
                if int(card.get("node_start") or 0) <= end <= int(card.get("node_end") or 0):
                    pulled = self._pull_context_cards(
                        card, 30, query, pull_mode="adjacent",
                    )
                    hit = self.pack_hit(
                        pulled,
                        surface_mode="continuity",
                        match_score=0.85,
                        focus_card=card,
                    )
                    if hit:
                        hit["layer"] = 2
                        new_state = build_state_from_hit(
                            hit,
                            message_count=message_count,
                            topic_keys=topic_keys,
                            layer1_compact=hit["content"],
                        )
                        return {
                            "hits": [hit],
                            "show_popup": True,
                            "new_state": new_state,
                            "clear_state": False,
                        }

        if state:
            return {**empty, "clear_state": True}
        return empty

    def surface(
        self,
        query: str,
        *,
        augmented: str | None = None,
        continuity: dict | None = None,
        is_continuation: bool = False,
        is_greeting: bool = False,
        surface_state: dict | None = None,
        message_count: int = 0,
    ) -> list[dict]:
        out = self.surface_with_policy(
            query,
            augmented=augmented,
            continuity=continuity,
            is_continuation=is_continuation,
            is_greeting=is_greeting,
            surface_state=surface_state,
            message_count=message_count,
        )
        return out.get("hits") or []

    def timeline_tail_hits(self) -> list[dict]:
        cfg = _cards_cfg(self.config)
        if not bool(cfg.get("timeline_tail_enabled", True)):
            return []
        cards = self.timeline_tail_cards()
        if not cards:
            return []
        hit = self.pack_hit(cards, surface_mode="timeline_tail", match_score=0.72)
        return [hit] if hit else []

    def _with_timeline_tail(self, hits: list[dict]) -> list[dict]:
        cfg = _cards_cfg(self.config)
        if not bool(cfg.get("timeline_tail_enabled", True)):
            return hits
        if not hits:
            return self.timeline_tail_hits()

        tail_hits = self.timeline_tail_hits()
        if not tail_hits:
            return hits

        primary_ids = set()
        for h in hits:
            primary_ids.update(h.get("card_ids") or [])
            if h.get("card_id"):
                primary_ids.add(h.get("card_id"))

        tail = tail_hits[0]
        tail_ids = set(tail.get("card_ids") or [])
        if tail.get("card_id"):
            tail_ids.add(tail.get("card_id"))
        if tail_ids & primary_ids:
            return hits

        if not bool(cfg.get("timeline_tail_with_match", True)):
            return hits

        return hits + [tail]


# ─────────────────────────────────────────────────────────────
# 评分校准与因素层（优化方向 ②④，2026-08-15）
#   ② 向量校准：dashscope 中文余弦集中窄带（0.2–0.6），与文本 norm（0–1）
#     不同刻度 → affine 拉伸到同刻度，让门控 0.5 落在真匹配区间。
#     参数 surfacing.emb_cal_low / emb_cal_high 由 gate_scan 扫描定稿。
#   ④ importance/recency 加性因素：围绕 0.5 中性点，可正可负；
#     默认权重 0（关闭），由 gate_scan 扫描定稿后写入 config。
#     最终 norm = clamp01(max(text_norm, emb_cal) + factors)
# ─────────────────────────────────────────────────────────────

def _surf_score_cfg(config: dict) -> dict:
    return (config or {}).get("surfacing", {}) or {}


def _norm_text_score(raw: float, config: dict) -> float:
    """文本原始分 → [0,1] 归一。

    linear（旧行为）: min(1.0, raw/100)，超过 100 硬截断——单个稀有词命中
    标题+正文（idf×10 + idf×5）即可能冲到 1.0，制造假满分并丢失区分度。
    soft: raw/(raw+K)，单调饱和曲线：排序不变，但顶部不再饱和到 1.0，
    单稀有词命中只能拿到 ~0.4~0.5，需要多证据叠加才接近满分。
    """
    sf = _surf_score_cfg(config)
    mode = str(sf.get("text_norm_mode", "linear")).strip().lower()
    raw = max(0.0, float(raw))
    if mode == "soft":
        k = max(1.0, float(sf.get("text_norm_k", 100.0) or 100.0))
        return raw / (raw + k)
    return min(1.0, raw / 100.0)


def calibrate_embedding_sim(sim: float, config: dict) -> float:
    """向量余弦 → 检索 norm 的校准映射（②）。

    soft 模式（text_norm_mode=soft）下对向量 norm 也套同一软饱和函数，
    保证「文本>向量」分支判定与线性时一致（soft 单调），避免只压文本、
    向量不动导致 text_or_avg 分支翻转、把强文本卡挤进 (tn+cal)/2 平均。
    """
    try:
        s = float(sim)
    except (TypeError, ValueError):
        return 0.0
    sf = _surf_score_cfg(config)
    low = float(sf.get("emb_cal_low", 0.15))
    high = float(sf.get("emb_cal_high", 0.65))
    if high <= low:
        high = low + 1e-6
    lin = min(1.0, max(0.0, (s - low) / (high - low)))
    mode = str(sf.get("text_norm_mode", "linear")).strip().lower()
    if mode == "soft":
        k = max(1e-6, float(sf.get("vec_norm_k", 1.0) or 1.0))
        return lin / (lin + k)
    return lin


def card_importance_norm(card: dict) -> float:
    """importance 1–10（或旧 0–1）→ 0–1；缺省 0.5（中性点）。"""
    raw = card.get("importance")
    try:
        val = float(raw) if raw is not None else 0.5
    except (TypeError, ValueError):
        return 0.5
    if val > 1.0:
        val = val / 10.0
    return max(0.0, min(1.0, val))


def card_recency_norm(card: dict, config: dict, now: "float | None" = None) -> float:
    """recency ∈ [0,1]：以 card.updated 为锚的指数衰减（④）。

    fresh=1 → half-life 后 0.5 → 趋近 0；无时间戳返回 0.5（中性）。
    """
    import datetime as _dt
    sf = _surf_score_cfg(config)
    half_days = max(0.5, float(sf.get("score_recency_half_life_days", 14.0)))
    ts = str(card.get("updated") or card.get("created") or "").strip()
    if not ts:
        return 0.5
    try:
        t = _dt.datetime.fromisoformat(ts)
        if t.tzinfo is None:
            t = t.replace(tzinfo=_dt.timezone.utc)
        if now is None:
            now_dt = _dt.datetime.now(_dt.timezone.utc)
        else:
            now_dt = _dt.datetime.fromtimestamp(float(now), _dt.timezone.utc)
        age_days = max(0.0, (now_dt - t).total_seconds() / 86400.0)
    except (ValueError, TypeError, OSError, OverflowError):
        return 0.5
    return float(2.0 ** (-age_days / half_days))


def card_boost_factors(card: dict, config: dict, now: "float | None" = None) -> float:
    """④ importance + recency 加性因素（围绕 0.5 中性点，可为负）。"""
    sf = _surf_score_cfg(config)
    w_imp = float(sf.get("score_importance_weight", 0.0))
    w_rec = float(sf.get("score_recency_weight", 0.0))
    f = 0.0
    if w_imp:
        f += w_imp * (card_importance_norm(card) - 0.5)
    if w_rec:
        f += w_rec * (card_recency_norm(card, config, now) - 0.5)
    return f


def _card_search_hit(card: dict, score: float, source: str) -> dict:
    return {
        "id": card.get("id") or "",
        "title": card.get("title") or "",
        "summary": (card.get("summary") or card.get("excerpt") or "").strip(),
        "category": card.get("category") or "未分类",
        "keywords": list(card.get("topic_labels") or []),
        "timestamp": str(card.get("updated") or card.get("created") or ""),
        "score": float(score),
        "source": source,
        "memory_group_id": card.get("memory_group_id"),
        "chain_id": card.get("chain_id"),
    }


async def _search_hybrid_once(
    query: str,
    config: dict,
    *,
    ember_embedding=None,
    limit: int = 20,
    augmented: str | None = None,
    pool: list[dict] | None = None,
) -> list[dict]:
    """CardStore text match + optional embedding fallback recall.

    v3.2（文本优先 + embedding 兜底）：
    - 文本命中卡是主信号（精确证据），分数 = text_score/100，保持不变。
    - embedding 只做「兜底召回」：文本没命中的卡，用校准后的余弦 ×
      emb_fallback_weight 降权召回，排在文本命中卡之后，用于补位
      文本检索覆盖不到的抽象卡。embedding 命中文本已命中的卡时**不覆盖**。
    - 最终分数叠加 importance/recency 因素（card_boost_factors，默认 0）。
    """
    q = (query or "").strip()
    if not q:
        return []

    surfacing = CardSurfacing(config)
    sf = _surf_score_cfg(config)
    fallback_w = float(sf.get("emb_fallback_weight", 0.3))
    fusion = str(sf.get("emb_fusion", "fallback")).strip().lower()
    if fusion not in ("fallback", "max", "weighted", "text_or_avg"):
        fusion = "fallback"
    min_cos = float(sf.get("emb_min_cosine", 0.0))
    w_text = float(sf.get("emb_text_weight", 0.5))
    w_vec = float(sf.get("emb_vec_weight", 0.5))
    cand_limit = max(limit, int(float(sf.get("emb_candidate_mult", 3.0)) * limit))
    by_id: dict[str, dict] = {}
    text_norm_by_id: dict[str, float] = {}
    # 时间索引预过滤（检索函数内）：月份/时间范围意图 → 收窄候选卡，
    # 文本侧（matching_cards）与向量侧（allow_ids）同源过滤。
    allow_ids = None
    if pool is not None:
        pool = _time_filter_cards(pool, q, config)
        allow_ids = {str(c.get("id") or "") for c in pool if c.get("id")}
    else:
        # pool=None：文本侧由 _search_pool 内部全量过滤；
        # 向量侧需同源 allow_ids，从全量卡计算（无时间过滤时保持 None）。
        _all = surfacing.cards.list_all()
        _filtered = _time_filter_cards(_all, q, config)
        if _filtered is not _all:
            allow_ids = {str(c.get("id") or "") for c in _filtered if c.get("id")}

    for text_score, card in surfacing.matching_cards(q, augmented=augmented, limit=cand_limit, pool=pool):
        cid = str(card.get("id") or "")
        if not cid:
            continue
        norm_score = _norm_text_score(float(text_score), config)
        text_norm_by_id[cid] = norm_score
        by_id[cid] = _card_search_hit(card, norm_score, "text")

    summary_split = bool(sf.get("emb_summary_split", False))

    if ember_embedding and ember_embedding.enabled:
        try:
            vec_hits = await ember_embedding.search_by_text(
                q, top_k=cand_limit, min_cosine=min_cos, item_type="card",
            )
            card_sim: dict[str, float] = {}
            for item_id, _itype, sim in vec_hits:
                card_sim[str(item_id)] = sim

            # 摘要分句子向量召回（max-pool 到卡），与整卡向量互补
            sum_best: dict[str, float] = {}
            if summary_split and getattr(ember_embedding, "summary_split_enabled", False):
                try:
                    sum_hits = await ember_embedding.search_by_text(
                        q, top_k=cand_limit, min_cosine=min_cos, item_type="summary",
                    )
                    for item_id, _itype, sim in sum_hits:
                        base = ember_embedding.card_id_from_summary_item(str(item_id))
                        if base:
                            sum_best[base] = max(sum_best.get(base, 0.0), sim)
                except Exception as e:
                    logger.warning(f"Card summary-vec search failed: {e}")

            # 合并候选卡：整卡向量命中 ∪ 分句向量命中
            for cid in set(card_sim) | set(sum_best):
                if allow_ids is not None and cid not in allow_ids:
                    continue
                card = surfacing.cards.get(cid)
                if not card:
                    continue
                cal = calibrate_embedding_sim(card_sim.get(cid, 0.0), config)
                if summary_split and cid in sum_best:
                    cal = max(cal, calibrate_embedding_sim(sum_best[cid], config))
                if cid in by_id:
                    # 文本已命中：按融合策略决定是否覆盖主信号
                    tn = text_norm_by_id[cid]
                    if fusion == "max":
                        if cal > tn:
                            by_id[cid] = _card_search_hit(card, cal, "embedding")
                    elif fusion == "weighted":
                        by_id[cid] = _card_search_hit(
                            card, w_text * tn + w_vec * cal, "hybrid",
                        )
                    elif fusion == "text_or_avg":
                        # 文本 > 向量 → 取文本（强文本不被弱向量拉低）；
                        # 文本 <= 向量 → 取平均（向量语义命中可补足文本）
                        if tn > cal:
                            by_id[cid] = _card_search_hit(card, tn, "text")
                        else:
                            by_id[cid] = _card_search_hit(
                                card, (tn + cal) / 2.0, "hybrid",
                            )
                    # fallback：embedding 不覆盖文本主信号
                    continue
                # 文本未命中：embedding 兜底召回
                if fusion == "max":
                    by_id[cid] = _card_search_hit(card, cal, "embedding")
                elif fusion == "weighted":
                    by_id[cid] = _card_search_hit(card, w_vec * cal, "embedding")
                else:  # fallback / text_or_avg：向量兜底降权召回
                    by_id[cid] = _card_search_hit(card, cal * fallback_w, "embedding")
        except Exception as e:
            logger.warning(f"Card embedding search failed: {e}")

    # ④ importance/recency 因素叠加（对合并后的 base norm 统一施加）
    for h in by_id.values():
        base = float(h.get("score") or 0)
        card = surfacing.cards.get(str(h.get("id") or ""))
        if card is None:
            continue
        h["score"] = min(1.0, max(0.0, base + card_boost_factors(card, config)))
        h["importance"] = round(card_importance_norm(card), 4)
        h["recency"] = round(card_recency_norm(card, config), 4)

    hits = sorted(by_id.values(), key=lambda h: float(h.get("score") or 0), reverse=True)
    return hits[:limit]


_RRF_K = 60.0


def _rrf_fuse(hit_lists, topn):
    """Fuse multiple ranked hit lists via Reciprocal Rank Fusion (RRF)."""
    scores = {}
    by_id = {}
    for lst in hit_lists:
        for rank, h in enumerate(lst, 1):
            cid = str(h.get("id") or "")
            if not cid:
                continue
            by_id.setdefault(cid, h)
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (_RRF_K + rank)
    ordered = sorted(scores.items(), key=lambda x: -x[1])
    out = []
    for cid, rrf in ordered:
        h = by_id.get(cid)
        if h is None:
            continue
        hit = dict(h)
        hit["score"] = round(rrf, 6)
        hit["source"] = "concept_fuse"
        out.append(hit)
        if len(out) >= topn:
            break
    return out


async def _llm_rerank_soft_fuse(
    query: str,
    hits: list[dict],
    config: dict,
    limit: int,
) -> list[dict]:
    """LLM listwise rerank + soft RRF fusion with the original rank.

    Expand to a larger pool, ask the LLM to listwise-rank title+excerpt, then
    fuse: fused = text_rrf + w * llm_rrf. The LLM order only perturbs the
    original order — it never fully replaces it — so precise text matches
    (quote hits) are not overridden by the LLM's semantic judgment.
    """
    from llm_rerank import ListwiseReranker
    from card_store import CardStore

    rr_cfg = (config.get("retrieval") or {}).get("llm_rerank", {}) or {}
    reranker = ListwiseReranker(config)
    if not reranker.enabled or not reranker.client:
        return hits[:limit]

    store = CardStore(config)
    candidates: list[dict] = []
    for h in hits:
        cid = str(h.get("id") or "")
        card = store.get(cid)
        if card:
            candidates.append({
                "id": cid,
                "title": card.get("title") or "",
                "excerpt": card.get("excerpt") or "",
            })
    if len(candidates) < 2:
        return hits[:limit]

    ranking = await reranker.rerank(query, candidates)
    if not ranking:
        return hits[:limit]

    w = float(rr_cfg.get("fusion_weight", 0.5))
    rrf_k = float(rr_cfg.get("rrf_k", 60.0))
    text_rrf = {c["id"]: 1.0 / (rrf_k + i + 1) for i, c in enumerate(candidates)}
    llm_rrf: dict[str, float] = {}
    for rank, idx in enumerate(ranking, 1):
        if idx < len(candidates):
            llm_rrf[candidates[idx]["id"]] = 1.0 / (rrf_k + rank)

    fused = {cid: text_rrf[cid] + w * llm_rrf.get(cid, 0.0) for cid in text_rrf}
    ordered = sorted(fused.items(), key=lambda x: -x[1])
    by_id = {str(h.get("id") or ""): h for h in hits}

    out: list[dict] = []
    for cid, rrf in ordered:
        h = by_id.get(cid)
        if h is None:
            continue
        hit = dict(h)
        hit["score"] = round(rrf, 6)
        hit["source"] = "llm_rerank"
        out.append(hit)
        if len(out) >= limit:
            break
    return out


async def search_cards_hybrid(
    query: str,
    config: dict,
    *,
    ember_embedding=None,
    limit: int = 20,
    augmented: str | None = None,
    pool: list[dict] | None = None,
) -> list[dict]:
    """Hybrid card retrieval (text + optional vector) with optional concept
    expansion and optional LLM listwise rerank.

    - retrieval.concept_expand.enabled: LLM rewrites the query into category
      words (no answer leakage), both lists fused via RRF.
    - retrieval.llm_rerank.enabled: expand to a larger pool, LLM listwise-ranks
      title+excerpt, then soft-fuse LLM rank with the original rank.
    """
    q = (query or "").strip()
    if not q:
        return []

    sf = _surf_score_cfg(config)
    retrieval_cfg = config.get("retrieval") or {}
    ce_cfg = retrieval_cfg.get("concept_expand", {}) or {}
    rr_cfg = retrieval_cfg.get("llm_rerank", {}) or {}
    concept_enabled = bool(ce_cfg.get("enabled", False))
    rerank_enabled = bool(rr_cfg.get("enabled", False))

    if not concept_enabled and not rerank_enabled:
        return await _search_hybrid_once(
            q, config, ember_embedding=ember_embedding, limit=limit,
            augmented=augmented, pool=pool,
        )

    inner_limit = max(limit, int(float(sf.get("emb_candidate_mult", 3.0)) * limit), 40)
    base = await _search_hybrid_once(
        q, config, ember_embedding=ember_embedding, limit=inner_limit,
        augmented=augmented, pool=pool,
    )

    if concept_enabled:
        from concept_expand import ConceptExpander
        expander = ConceptExpander(config)
        concept_q = await expander.expand(q)
        if concept_q and concept_q != q:
            concept_hits = await _search_hybrid_once(
                concept_q, config, ember_embedding=ember_embedding, limit=inner_limit,
                augmented=augmented, pool=pool,
            )
            base = _rrf_fuse([base, concept_hits], inner_limit)

    if rerank_enabled:
        base = await _llm_rerank_soft_fuse(q, base, config, limit)

    return base[:limit]

