# ============================================================
# Module: Card field helpers (card_fields.py)
# Slice-time labels / title / summary / category — shared by
# LiveCardBridge and TopicSlicer. Keeps recall fields consistent.
# ============================================================

from __future__ import annotations

import re
from typing import Iterable

from card_store import VALID_CATEGORIES, clean_topic_labels, normalize_category
from memory_match import extract_keywords

_SUMMARY_MAX = 120
_TITLE_MAX = 40

_ROLE_MARK_RE = re.compile(
    r"\[(?:用户|助手|User|Assistant|user|assistant)\]",
)
_ROLE_LINE_RE = re.compile(
    r"^\[(?:用户|助手|User|Assistant|user|assistant)\]\s*",
)
_NODE_HEADER_RE = re.compile(r"^节点\d+(?:\([^)]*\))?$")

_LABEL_STOPWORDS = frozenset({
    "用户", "助手", "user", "assistant", "User", "Assistant",
    "这个", "那个", "一个", "我们", "你们", "他们", "她们",
    "什么", "怎么", "哪个", "不是", "可以", "没有", "因为",
    "所以", "但是", "然后", "还是", "已经", "自己", "这样",
    "那样", "现在", "时候", "东西", "地方", "问题", "内容",
})

# Common Chinese surnames (single-char) for heuristic name recovery.
_CN_SURNAMES = frozenset(
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
    "戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳鲍史唐"
    "费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平"
    "黄和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝"
    "董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊"
    "胡凌霍虞万支柯管卢莫经房裘缪干解应宗丁宣邓郁单杭洪包诸左石崔吉"
    "钮龚程邢滑裴陆荣翁荀羊於惠甄曲家封芮储靳松井段富巫乌焦巴弓牧谷"
    "车侯蓬全班仰秋仲伊宫宁仇栾暴甘厉戎祖武符刘景詹束龙叶幸司韶郜黎"
    "蓟薄印宿白怀蒲从鄂索咸籍赖卓蔺屠蒙池乔阴胥能苍双闻莘党翟谭贡劳"
    "逄姬申扶堵冉宰郦雍璩桑桂濮牛寿通边扈燕冀浦尚农温别庄晏柴瞿阎充"
    "慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙"
    "东欧殳沃利蔚越夔隆师巩聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须"
    "丰巢关蒯相查后荆红游竺权逯盖益桓言福"
)

_RELATION_TERMS = (
    "母亲", "妈妈", "妈", "父亲", "爸爸", "爸", "爹", "娘",
    "姐姐", "妹妹", "哥哥", "弟弟", "嫂子", "姐夫",
    "老婆", "老公", "妻子", "丈夫", "女友", "男友",
    "女儿", "儿子", "孩子", "朋友", "同事", "老师", "同学",
    "老板", "室友", "邻居",
)

_REL_PATTERN = re.compile(
    r"([\u4e00-\u9fff]{2,3}|[A-Z][a-z]{1,20})"
    r"的"
    r"(" + "|".join(re.escape(t) for t in sorted(_RELATION_TERMS, key=len, reverse=True)) + r")"
)

_NAME_TRAIL_BAD = frozenset(
    "的了着过说让是在和与跟对把被从到也都会能早晚点个得地上下来去回"
)

_PRONOUN_RE = re.compile(r"(他|她|它)")
_REL_ALT = "|".join(re.escape(t) for t in sorted(_RELATION_TERMS, key=len, reverse=True))
_REL_TAIL_RE = re.compile(rf"的({_REL_ALT})")

_CATEGORY_MAP = {
    "personal": "个人记忆",
    "technical": "技术记忆",
    "work": "工作记忆",
    "opinion": "工作记忆",
    "project": "工作记忆",
    "uncategorized": "未分类",
}

TOPIC_SEEDS = {
    "personal": [
        "感觉", "喜欢", "记得", "朋友", "家人", "妈妈", "爸爸",
        "开心", "难过", "想念", "爱", "情绪", "心情", "累", "困",
        "饿", "家里", "回忆", "睡觉", "晚安",
    ],
    "technical": [
        "代码", "bug", "部署", "API", "数据", "设计", "前端", "后端",
        "架构", "性能", "测试", "重构", "优化", "接口", "数据库", "服务",
        "配置", "环境", "编译", "调试", "算法", "模型", "协议", "框架",
        "库", "类型", "实现", "embedding", "插件", "工具",
    ],
    "work": [
        "项目", "进度", "目标", "计划", "任务", "需求", "截止", "交付",
        "版本", "迭代", "发布", "方案", "会议", "协作", "排期", "复盘",
        "推荐", "对比",
    ],
}

_WEAK_SEEDS = frozenset({
    "之前", "开始", "觉得", "应该", "考虑", "需要", "地方", "完成",
    "喜欢", "记得", "决定", "选择", "想法", "建议",
})

_EN_NAME_STOP = frozenset({
    "the", "and", "for", "with", "from", "this", "that", "have", "been",
    "will", "your", "user", "assistant", "http", "https", "true", "false",
    "null", "none", "ember", "cursor", "python", "json", "api",
})


def strip_role_markers(text: str) -> str:
    return _ROLE_MARK_RE.sub(" ", text or "")


def _is_likely_cn_name(tok: str) -> bool:
    s = (tok or "").strip()
    if len(s) < 2 or len(s) > 3:
        return False
    if not re.fullmatch(r"[\u4e00-\u9fff]+", s):
        return False
    if s[0] not in _CN_SURNAMES:
        return False
    if s in _LABEL_STOPWORDS or s in _RELATION_TERMS:
        return False
    if any(c in _NAME_TRAIL_BAD for c in s[1:]):
        return False
    return True


def _is_likely_en_name(tok: str) -> bool:
    s = (tok or "").strip()
    if not re.fullmatch(r"[A-Z][a-z]{1,20}", s):
        return False
    return s.lower() not in _EN_NAME_STOP


def extract_person_names(text: str) -> list[str]:
    """Real person names (any language heuristics), not abstract role words."""
    raw = strip_role_markers(text or "")
    if not raw.strip():
        return []
    seen: set[str] = set()
    out: list[str] = []

    def _add(name: str) -> None:
        n = (name or "").strip()
        if not n or n in seen or n in _LABEL_STOPWORDS or n in _RELATION_TERMS:
            return
        seen.add(n)
        out.append(n)

    try:
        import jieba.posseg as pseg
        for w, flag in pseg.cut(raw):
            tok = str(w).strip()
            if flag in ("nr", "nrt") and len(tok) >= 2:
                _add(tok)
    except Exception:
        pass

    for m in _REL_TAIL_RE.finditer(raw):
        start = m.start()
        for length in (3, 2):
            if start < length:
                continue
            who = raw[start - length: start]
            if _is_likely_cn_name(who) or who in out:
                _add(who)
                break

    candidates: list[str] = []
    for m in re.finditer(r"[\u4e00-\u9fff]{2,3}", raw):
        tok = m.group(0)
        if _is_likely_cn_name(tok):
            candidates.append(tok)
    candidates.sort(key=len, reverse=True)
    for tok in candidates:
        if any(tok != other and tok in other for other in out):
            continue
        _add(tok)

    # English given names only in explicit person contexts (avoid Agent/Furnace false positives).
    for m in re.finditer(
        r"(?:叫|是|和|跟|与|认识|朋友|met|called|meet|name(?:d)?)\s*([A-Z][a-z]{1,20})\b",
        raw,
        flags=re.I,
    ):
        if _is_likely_en_name(m.group(1)):
            _add(m.group(1))
    for m in re.finditer(r"\b([A-Z][a-z]{1,20})\s+(?:said|says|told|asks|asked|called|met)\b", raw):
        if _is_likely_en_name(m.group(1)):
            _add(m.group(1))

    return out


def extract_relation_labels(text: str, persons: list[str] | None = None) -> list[str]:
    """e.g. 周言的妈妈 — keep person-anchored relation phrases for recall."""
    raw = strip_role_markers(text or "")
    persons = list(persons or extract_person_names(raw))
    seen: set[str] = set()
    out: list[str] = []

    def _add(label: str) -> None:
        s = (label or "").strip()
        if not s or s in seen:
            return
        seen.add(s)
        out.append(s)

    # Look back from 「的{关系}」 so we don't swallow verbs into the name (说周言的妈妈).
    for m in _REL_TAIL_RE.finditer(raw):
        rel = m.group(1)
        start = m.start()
        who = ""
        for length in (3, 2):
            if start < length:
                continue
            cand = raw[start - length: start]
            if _is_likely_cn_name(cand) or cand in persons:
                who = cand
                break
        if not who:
            # English name immediately before 的
            m_en = re.search(r"([A-Z][a-z]{1,20})$", raw[max(0, start - 24): start])
            if m_en and (_is_likely_en_name(m_en.group(1)) or m_en.group(1) in persons):
                who = m_en.group(1)
        if who:
            _add(f"{who}的{rel}")

    if persons:
        for m in re.finditer(rf"(他|她|它)的({_REL_ALT})", raw):
            prefix = raw[: m.start()]
            bound = None
            for name in reversed(persons):
                if name in prefix:
                    bound = name
                    break
            if bound:
                _add(f"{bound}的{m.group(2)}")

    return out


def labels_from_text(text: str, *, max_labels: int = 8) -> list[str]:
    """Slice-time topic_labels: persons + relations first, then content keywords."""
    cleaned = strip_role_markers(text or "")
    persons = extract_person_names(cleaned)
    relations = extract_relation_labels(cleaned, persons)

    ordered: list[str] = []
    seen: set[str] = set()

    def _push(items: Iterable[str]) -> None:
        for it in items:
            s = str(it or "").strip()
            if not s or s in seen or s in _LABEL_STOPWORDS:
                continue
            if s in VALID_CATEGORIES:
                continue
            seen.add(s)
            ordered.append(s)

    _push(persons)
    _push(relations)

    for kw in extract_keywords(cleaned):
        if len(kw) < 2:
            continue
        if kw in _LABEL_STOPWORDS:
            continue
        _push([kw])
        if len(ordered) >= max_labels:
            break

    return clean_topic_labels(ordered[:max_labels])


def labels_from_window(window: list[dict], *, max_labels: int = 8) -> list[str]:
    text = "\n".join(str(n.get("content") or "") for n in window)
    return labels_from_text(text, max_labels=max_labels)


def _prose_lines_from_body(body: str) -> list[tuple[str, str]]:
    """Return (role, text) lines; role is user/assistant/other."""
    out: list[tuple[str, str]] = []
    for ln in (body or "").splitlines():
        s = (ln or "").strip()
        if not s:
            continue
        if s.startswith(("[链 ", "摘要:")) or _NODE_HEADER_RE.match(s):
            continue
        if s in ("---", "```") or s.startswith("```"):
            continue
        role_m = _ROLE_LINE_RE.match(s)
        if role_m:
            rest = s[role_m.end():].strip()
            if not rest:
                continue
            tag = s[role_m.start(): role_m.end()]
            role = "user" if "用户" in tag or "user" in tag.lower() or "User" in tag else "assistant"
            out.append((role, rest))
            continue
        if s.startswith(("[", "（")):
            continue
        out.append(("other", s))
    return out


_GREETING_RE = re.compile(
    r"^(早呀|早啊|早安|晚安|好呀|好的|嗯|是嘛|收到|了解|记下了|回聊)"
    r"[。！？~～.…\s]*$"
)
_TEST_NOISE_RE = re.compile(r"测试标记|测试语料|不是真实记忆|虚构人物")
_LEAD_GREETING_RE = re.compile(
    r"^(早呀|早啊|早安|嗯|好呀|是嘛)[。！？~～，,\s]+"
)
_CLOSER_RE = re.compile(r"^(有点困|其他的明早|明早再聊|回头再聊|先去遛狗了|我先去遛狗|困了就睡)")
_FALSE_PERSON = frozenset({
    "谢谢", "安静", "明白", "回来", "自己", "我们", "他们", "她们",
    "可以", "因为", "所以", "但是", "然后", "还是", "已经", "这样",
    "现在", "时候", "东西", "地方", "问题", "内容", "折回来", "里太",
})


def _is_noise_line(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 8:
        return True
    if _TEST_NOISE_RE.search(t):
        return True
    if _GREETING_RE.match(t):
        return True
    if _CLOSER_RE.match(t) and len(t) < 28:
        return True
    return False


def _strip_leading_greeting(text: str) -> str:
    return _LEAD_GREETING_RE.sub("", (text or "").strip(), count=1).strip()


def _first_clause(text: str, max_len: int) -> str:
    s = _strip_leading_greeting(text or "")
    if not s:
        return ""
    parts = re.split(r"[。！？；\n]", s)
    for i, part in enumerate(parts):
        head = (part or "").strip()
        if len(head) < 6 or _is_noise_line(head):
            continue
        out = head + ("。" if i < len(parts) - 1 or s.endswith(("。", "！", "？")) else "")
        if len(out) > max_len:
            out = out[: max_len - 1].rstrip() + "…"
        return out
    s = s.strip()
    if _is_noise_line(s):
        return ""
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip() + "…"
    return s


def _score_clause(clause: str, persons: list[str]) -> int:
    t = (clause or "").strip()
    if not t:
        return -1
    score = min(len(t), 40)
    if any(p in t for p in persons):
        score += 30
    if t.startswith(("早", "嗯", "好呀", "是嘛")):
        score -= 8
    return score


def title_and_summary_from_text(body: str, *, fallback: str = "") -> tuple[str, str]:
    """Title/summary from distinctive user lines — skip greetings and test banners."""
    lines = _prose_lines_from_body(body)
    user_lines = [t for r, t in lines if r == "user"]
    asst_lines = [t for r, t in lines if r == "assistant"]
    other_lines = [t for r, t in lines if r == "other"]
    dialogue = "\n".join(t for r, t in lines if r in ("user", "assistant"))
    persons = [
        p for p in extract_person_names(dialogue)
        if p not in _FALSE_PERSON and (_is_likely_cn_name(p) or _is_likely_en_name(p))
    ]
    rels = [
        r for r in extract_relation_labels(dialogue, persons)
        if r not in _FALSE_PERSON
    ]

    scored: list[tuple[int, str]] = []
    for raw in user_lines:
        clause = _first_clause(raw, 48)
        if not clause:
            continue
        scored.append((_score_clause(clause, persons), clause))
    scored.sort(key=lambda x: -x[0])

    title = ""
    if scored:
        title = scored[0][1]
    if not title:
        primary = next((t for t in user_lines if not _is_noise_line(t)), "")
        if not primary:
            primary = other_lines[0] if other_lines else (asst_lines[0] if asst_lines else fallback)
        title = _first_clause(primary, _TITLE_MAX) or (fallback or "chat segment")[:_TITLE_MAX]
    if persons and persons[0] not in title and len(title) <= 28:
        title = f"{persons[0]} · {title}"
    if len(title) > _TITLE_MAX:
        title = title[: _TITLE_MAX - 1].rstrip() + "…"

    clauses: list[str] = []
    title_core = title.rstrip("。.…")
    for _sc, clause in scored:
        core = clause.rstrip("。.…")
        if not core or core == title_core or core in title_core or title_core in core:
            continue
        if any(core == c.rstrip("。.…") for c in clauses):
            continue
        clauses.append(core)
        if len(clauses) >= 3:
            break
    summary = "；".join(clauses)
    if not summary:
        named = [p for p in (persons + rels)[:4] if p]
        summary = "；".join(named) if named else title
    return title[:_TITLE_MAX], summary[:_SUMMARY_MAX]


def title_and_summary_from_window(window: list[dict], body: str = "", *, fallback: str = "") -> tuple[str, str]:
    if not body:
        body = "\n".join(str(n.get("content") or "") for n in window)
    fb = fallback or "chat segment"
    return title_and_summary_from_text(body, fallback=fb)


def classify_text(text: str, labels: list[str] | None = None) -> str:
    """Return one of VALID_CATEGORIES; 未分类 only when nothing hits."""
    cleaned = strip_role_markers(text or "")
    kw_set = {
        kw for kw in extract_keywords(cleaned)
        if len(kw) >= 2 and kw not in _LABEL_STOPWORDS
    }
    if labels:
        kw_set.update(str(x).strip() for x in labels if str(x).strip())

    scores: dict[str, int] = {}
    for cat, seeds in TOPIC_SEEDS.items():
        hit = 0
        for seed in seeds:
            if seed in kw_set:
                hit += 1
            elif seed and seed not in _WEAK_SEEDS and seed in cleaned:
                hit += 1
        if hit:
            scores[cat] = hit
    if not scores:
        return "未分类"
    key = max(scores, key=scores.get)
    return _CATEGORY_MAP.get(key, "未分类")


def ensure_category(
    raw_category: str | None,
    text: str,
    labels: list[str] | None = None,
) -> str:
    """Prefer explicit category; if 未分类, try seed classify before giving up."""
    cat = normalize_category(raw_category)
    if cat != "未分类":
        return cat
    guessed = classify_text(text, labels=labels)
    return normalize_category(guessed)


def category_for_window(window: list[dict], labels: list[str] | None = None) -> str:
    text = "\n".join(str(n.get("content") or "") for n in window)
    return ensure_category(None, text, labels=labels)


def refresh_segment_totals(card_store, segment_group: str) -> None:
    if not segment_group:
        return
    cards = card_store.cards_in_group(segment_group)
    total = len(cards)
    for i, c in enumerate(cards):
        want_idx = i + 1
        changed = False
        if int(c.get("segment_total") or 0) != total:
            c["segment_total"] = total
            changed = True
        if int(c.get("segment_index") or 0) != want_idx:
            c["segment_index"] = want_idx
            changed = True
        if changed:
            card_store.save(c)
