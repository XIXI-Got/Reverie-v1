# ============================================================
# Module: Chain-aware surfacing (chain_surfacing.py)
# v2: topic index → dialogue chain narrative vs node pinpoint.
# extraction_sort: narrative (default) | timeline | by_topic
#
# Pipeline map: docs/surfacing_pipeline.md
# Query-intent registry + classify_query_intent() — single per-turn classification
# shared with narrative_window and card_surfacing (via surfacing_session).
# Scorers: _score_node_for_query (nodes), CardSurfacing._score_card (cards),
# bucket_manager decay/vector (fallback). Policy lives in surface_with_policy.
# ============================================================

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from card_surfacing import CardSurfacing
from chain_store import ChainStore
from topic_index import TopicIndexStore, build_topic_keyword_map
from ref_resolver import extract_ref_mentions, normalize_ref_slug
from utils import augment_query_with_context
from memory_match import (
    expand_keywords,
    keywords_for_search,
    resolve_match_mode,
    resolve_surfacing_match_mode,
    text_matches_query,
)

if TYPE_CHECKING:
    from bucket_manager import BucketManager

logger = logging.getLogger("reverie.chain_surfacing")

_DEFAULT_QUERY_PATTERNS: dict[str, list[str]] = {
    "detail": [
        "怎么", "如何", "哪一", "哪句", "具体", "细节", "原文", "什么意思", "解释一下", "步骤",
    ],
    "retrospective": [
        "之前", "还记得", "有没有", "提到过", "聊过", "回忆", "追溯", "那次", "当时", "回溯",
        "有没有说过", "你还记得",
    ],
    "retrospective_followup": ["之前", "上次", "那时"],
    "retrospective_verbs": ["聊", "说", "提到"],
    "emotion_intent": [
        r"i\s*love\s*u", "表白", "喜欢你", "爱你", "想念", "好可爱", "生气", "难过", "开心", "感动",
    ],
    "continuation": [
        "嗯", "好的", "好", "ok", "继续", "然后呢", "对了", "还有", "后来", "接下来",
        "是的", "行", "可以", "明白", "懂了",
    ],
    "generic_greeting": [
        "你好", "嗨", "哈喽", "hello", "hi", "早上好", "晚上好", "在吗",
    ],
}

_COMPILED_QUERY_PATTERNS: dict[int, dict[str, re.Pattern[str] | None]] = {}


@dataclass(frozen=True)
class QueryIntent:
    """Per-turn query classification for all surfacing pipelines."""

    detail: bool = False
    retrospective: bool = False
    emotion: bool = False
    continuation: bool = False
    greeting: bool = False
    followup: bool = False
    fresh_topic: bool = False
    light_opening: bool = False
    topic_mode: str = "neutral"
    pull_mode: str = "pinpoint"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict | None) -> "QueryIntent | None":
        if not isinstance(raw, dict):
            return None
        fields = cls.__dataclass_fields__
        try:
            return cls(**{k: raw[k] for k in fields if k in raw})
        except (TypeError, KeyError):
            return None


def classify_query_intent(
    query: str,
    config: dict | None = None,
    conv: dict | None = None,
    *,
    message_count: int | None = None,
) -> QueryIntent:
    """
    Classify query intent once per turn. Callers store result in
    surfacing_session.query_intent to avoid duplicate pattern scans.
    """
    q = (query or "").strip()
    msg_count = message_count
    if msg_count is None:
        msg_count = len((conv or {}).get("messages") or [])

    detail = is_detail_query(q, config)
    retrospective = is_retrospective_query(q, config)
    emotion = is_emotion_intent_query(q, config)
    continuation = is_continuation_query(q, config)
    greeting = is_generic_greeting(q, config)

    from narrative_window import is_followup_query
    from topic_mode import is_fresh_topic_request, is_light_opening, resolve_topic_mode

    followup = is_followup_query(q)
    fresh = is_fresh_topic_request(q)
    light = is_light_opening(q)
    topic_mode = resolve_topic_mode(q, conv, msg_count, config or {})

    if retrospective:
        pull_mode = "retrospective"
    elif detail:
        pull_mode = "adjacent"
    elif emotion:
        pull_mode = "pinpoint"
    else:
        pull_mode = "pinpoint"

    return QueryIntent(
        detail=detail,
        retrospective=retrospective,
        emotion=emotion,
        continuation=continuation,
        greeting=greeting,
        followup=followup,
        fresh_topic=fresh,
        light_opening=light,
        topic_mode=topic_mode,
        pull_mode=pull_mode,
    )


def _surfacing_cfg(config: dict | None = None) -> dict:
    from utils import load_config

    cfg = config if config is not None else load_config()
    return cfg.get("surfacing", {}) or {}


def _query_pattern_terms(config: dict | None = None) -> dict[str, list[str]]:
    from utils import load_config

    cfg = config if config is not None else load_config()
    merged = dict(_DEFAULT_QUERY_PATTERNS)
    surf_terms = (_surfacing_cfg(cfg).get("query_patterns") or {})
    chains_terms = ((cfg.get("chains") or {}).get("surfacing") or {}).get("query_patterns") or {}
    if isinstance(surf_terms, dict):
        for key, val in surf_terms.items():
            if isinstance(val, list):
                merged[key] = [str(v) for v in val if str(v).strip()]
    if isinstance(chains_terms, dict):
        for key, val in chains_terms.items():
            if isinstance(val, list):
                merged[key] = [str(v) for v in val if str(v).strip()]
    return merged


def _compile_alt_pattern(terms: list[str]) -> re.Pattern[str] | None:
    parts = [str(t).strip() for t in terms if str(t).strip()]
    if not parts:
        return None
    return re.compile("|".join(f"(?:{t})" for t in parts), re.I)


def _compile_anchor_pattern(terms: list[str], *, suffix: str) -> re.Pattern[str] | None:
    parts = [re.escape(str(t).strip()) for t in terms if str(t).strip()]
    if not parts:
        return None
    return re.compile(rf"^({'|'.join(parts)}){suffix}", re.I)


def _compiled_query_patterns(config: dict | None = None) -> dict[str, re.Pattern[str] | None]:
    from utils import load_config

    cfg = config if config is not None else load_config()
    cache_key = id(cfg)
    cached = _COMPILED_QUERY_PATTERNS.get(cache_key)
    if cached is not None:
        return cached

    terms = _query_pattern_terms(cfg)
    compiled = {
        "detail": _compile_alt_pattern(terms.get("detail") or []),
        "retrospective": _compile_alt_pattern(terms.get("retrospective") or []),
        "emotion_intent": _compile_alt_pattern(terms.get("emotion_intent") or []),
        "continuation": _compile_anchor_pattern(
            terms.get("continuation") or [],
            suffix=r"[，。!！?？~\s…]*$",
        ),
        "generic_greeting": _compile_anchor_pattern(
            terms.get("generic_greeting") or [],
            suffix=r"[!！?？~\s…]*$",
        ),
    }
    _COMPILED_QUERY_PATTERNS[cache_key] = compiled
    return compiled


def is_detail_query(query: str, config: dict | None = None) -> bool:
    pat = _compiled_query_patterns(config).get("detail")
    return bool(pat and pat.search(query or ""))


def is_retrospective_query(query: str, config: dict | None = None) -> bool:
    """User explicitly asks to recall past dialogue ('我们之前聊过…吗')."""
    q = (query or "").strip()
    if not q:
        return False
    terms = _query_pattern_terms(config)
    pat = _compiled_query_patterns(config).get("retrospective")
    if pat and pat.search(q):
        return True
    markers = terms.get("retrospective_followup") or ["之前", "上次", "那时"]
    verbs = terms.get("retrospective_verbs") or ["聊", "说", "提到"]
    marker_pat = "|".join(re.escape(m) for m in markers if m)
    verb_pat = "|".join(re.escape(v) for v in verbs if v)
    if marker_pat and verb_pat:
        return bool(re.search(rf"({marker_pat}).{{0,12}}({verb_pat})", q))
    return False


def is_emotion_intent_query(query: str, config: dict | None = None) -> bool:
    """Current-turn emotional / intent expression (pinpoint surfacing)."""
    pat = _compiled_query_patterns(config).get("emotion_intent")
    return bool(pat and pat.search(query or ""))


def surface_pull_mode(query: str, config: dict | None = None) -> str:
    """
    How wide to pull memory cards.
    - pinpoint: single best card (default chat / emotion / keyword)
    - adjacent: hit card ± N (continuation, mild context)
    - retrospective: wider chain slice for explicit recall questions
    """
    if config is not None:
        session = config.get("surfacing_session")
        if isinstance(session, dict):
            intent = QueryIntent.from_dict(session.get("query_intent"))
            if intent is not None:
                return intent.pull_mode

    if is_retrospective_query(query, config):
        return "retrospective"
    if is_detail_query(query, config):
        return "adjacent"
    if is_emotion_intent_query(query, config):
        return "pinpoint"
    return "pinpoint"


def is_generic_greeting(query: str, config: dict | None = None) -> bool:
    pat = _compiled_query_patterns(config).get("generic_greeting")
    q = (query or "").strip()
    return bool(pat and q and pat.match(q))


def get_surfacing_session(config: dict) -> dict:
    """Per-request session context (recent turns + chain continuity anchor)."""
    raw = config.get("surfacing_session")
    return raw if isinstance(raw, dict) else {}


def narrative_window_bounds(config: dict) -> tuple[int, int]:
    """Resolve before/after node expansion from per-turn session or config defaults."""
    from narrative_window import clamp_window, default_window, resolve_window_from_session

    win = resolve_window_from_session(config)
    if win:
        return win["before"], win["after"]
    d = default_window(config)
    return d["before"], d["after"]


def is_continuation_query(query: str, config: dict | None = None) -> bool:
    """True only for explicit continuation phrases — not memory keywords."""
    q = (query or "").strip()
    if not q:
        return False
    pat = _compiled_query_patterns(config).get("continuation")
    if pat and pat.match(q):
        return True
    # Very short acks without substantive tokens (嗯、好)
    if len(q) <= 3 and not re.search(r"[\u4e00-\u9fff]{2,}", q):
        return True
    return False


def extraction_sort_mode(config: dict) -> str:
    mode = str((config.get("chains") or {}).get("extraction_sort", "narrative")).strip().lower()
    return mode if mode in ("narrative", "timeline", "by_topic") else "narrative"


def _format_narrative_dialogue(
    entries: list[dict],
    *,
    max_chars: int = 2400,
) -> str:
    """Merge anchor window into plain dialogue — no chain/node headers."""
    parts: list[str] = []
    used = 0
    for ent in entries:
        body = ((ent.get("node") or {}).get("content") or "").strip()
        if not body:
            continue
        if used + len(body) > max_chars:
            remain = max_chars - used
            if remain > 80:
                parts.append(body[:remain] + "…")
            break
        parts.append(body)
        used += len(body) + 2
    return "\n\n".join(parts)


def _score_node_for_query(
    node: dict,
    query: str,
    config: dict,
    *,
    augmented: str | None = None,
) -> int:
    """Score how well a chain node matches the user query (title > body)."""
    q_strip = (query or "").strip()
    if not q_strip:
        return 0

    legacy = (node.get("legacy_name") or "").strip()
    score = 0
    if legacy:
        if text_matches_query(legacy, q_strip, resolve_surfacing_match_mode(config)):
            score += 50
        elif len(q_strip) >= 2 and q_strip.lower() in legacy.lower():
            score += 42

    if _node_matches_query(node, q_strip, config):
        score = max(score, 22)
    elif augmented and augmented != q_strip and _node_matches_query(node, augmented, config):
        score = max(score, 14)
    else:
        mode = resolve_surfacing_match_mode(config)
        kws = expand_keywords(keywords_for_search(q_strip, mode, config=config), config)
        blob = f"{legacy}\n{node.get('content', '')}".lower()
        for kw in kws:
            if not kw or len(kw) < 2:
                continue
            kl = kw.lower()
            if legacy and kl in legacy.lower():
                score += 10
            elif kl in blob:
                score += 1
    return score


def _narrative_about(anchor_ent: dict) -> str:
    n = anchor_ent.get("node") or {}
    topic_name = (anchor_ent.get("topic_name") or "").strip()
    legacy_name = (n.get("legacy_name") or "").strip()
    if topic_name and legacy_name:
        if legacy_name in topic_name or topic_name in legacy_name:
            return legacy_name or topic_name
        return f"{topic_name}里的{legacy_name}"
    return legacy_name or topic_name or "那段对话"


def _node_matches_query(node: dict, query: str, config: dict | None = None) -> bool:
    if not (query or "").strip():
        return True
    cfg = config or {}
    mode = resolve_surfacing_match_mode(cfg)
    title = node.get("legacy_name") or ""
    body = node.get("content") or ""
    searchable = f"{title}\n{body}"
    kws = expand_keywords(keywords_for_search(query, mode, config=cfg), cfg)
    return text_matches_query(searchable, query, mode, extra_keywords=kws)


def _topic_keyword_matches(query: str, keyword: str, config: dict) -> bool:
    mode = resolve_surfacing_match_mode(config)
    q = (query or "").strip()
    kw = (keyword or "").strip()
    if not q or not kw:
        return False
    if mode == "fuzzy":
        return (
            kw.lower() in q.lower()
            or q.lower() in kw.lower()
            or text_matches_query(kw, q, "fuzzy")
            or text_matches_query(q, kw, "fuzzy")
        )
    return kw.lower() in q.lower()


def _expand_contiguous(nodes: list[dict], matched: list[dict]) -> list[dict]:
    """Fill gaps between first and last query-matched node within a chain slice."""
    if not matched:
        return nodes
    idxs = [int(n.get("index", 0)) for n in matched if n.get("index")]
    if not idxs:
        return nodes
    lo, hi = min(idxs), max(idxs)
    return [n for n in nodes if lo <= int(n.get("index", 0)) <= hi]


def _node_preview(node: dict, max_len: int = 200) -> str:
    body = (node.get("content") or "").strip().replace("\n", " ")
    if len(body) <= max_len:
        return body
    return body[:max_len] + "…"


def _rank_nodes_by_query(nodes: list[dict], query: str, config: dict) -> list[dict]:
    """Score nodes by query relevance; fall back to the latest slice tail."""
    if not nodes:
        return []
    mode = resolve_surfacing_match_mode(config)
    kws = expand_keywords(keywords_for_search(query, mode, config=config), config)
    scored: list[tuple[int, int, dict]] = []
    for n in nodes:
        searchable = f"{n.get('legacy_name', '')}\n{n.get('content', '')}"
        score = 0
        if text_matches_query(searchable, query, mode, extra_keywords=kws):
            score += 10
        blob = searchable.lower()
        for kw in kws:
            if kw and kw.lower() in blob:
                score += 1
        scored.append((score, int(n.get("index", 0)), n))
    scored.sort(key=lambda x: (-x[0], x[1]))
    hits = [n for s, _, n in scored if s > 0]
    if hits:
        return hits
    tail = int((config.get("chains") or {}).get("topic_fallback_tail_nodes", 4))
    return [n for _, _, n in scored[-tail:]]


def _build_timeline_nodes(entries: list[dict]) -> list[dict]:
    nodes: list[dict] = []
    for ent in entries:
        n = ent.get("node") or {}
        cid = str(ent.get("chain_id") or "")
        idx = int(n.get("index", 0))
        nodes.append({
            "bucket_id": str(n.get("legacy_bucket_id") or f"chain:{cid}:{idx}"),
            "chain_id": cid,
            "node_index": idx,
            "name": n.get("legacy_name") or f"节点{idx}",
            "topic_ref": ent.get("topic_ref"),
            "topic_name": ent.get("topic_name"),
            "preview": _node_preview(n),
        })
    return nodes


def _timeline_hit_name(
    entries: list[dict],
    *,
    continuity_only: bool = False,
) -> str:
    if not entries:
        return "记忆时间线"
    if continuity_only and len(entries) == 1:
        n = entries[0].get("node") or {}
        return f"{n.get('legacy_name') or '记忆接续'}（接续）"

    topics = [e.get("topic_name") for e in entries if e.get("topic_name")]
    names = [e.get("node", {}).get("legacy_name") for e in entries if e.get("node", {}).get("legacy_name")]
    idxs = [int(e["node"]["index"]) for e in entries if e.get("node", {}).get("index")]

    if len(entries) == 1:
        n = entries[0].get("node") or {}
        label = n.get("legacy_name") or topics[0] if topics else "记忆片段"
        return str(label)

    topic_label = topics[0] if topics else ""
    if names:
        lead = names[0]
        if len(names) > 1:
            lead = f"{lead} 等{len(entries)}段"
        if topic_label:
            return f"{topic_label} · {lead}"
        return lead
    if topic_label and idxs:
        return f"{topic_label} · 节点{min(idxs)}-{max(idxs)}"
    if idxs:
        return f"记忆时间线 · 节点{min(idxs)}-{max(idxs)}"
    return "记忆时间线"


def format_surfacing_hits(hits: list[dict]) -> list[str]:
    """Convert chain surfacing hits to chat context lines."""
    lines = []
    for h in hits:
        name = h.get("name") or h.get("id", "")
        body = (h.get("content") or "")[:800]
        prefix = ""
        if h.get("ref_match"):
            prefix = f"[ref:{h['ref_match']}] "
        if h.get("extraction_sort") == "timeline":
            prefix += "[时间线] "
        elif h.get("chain_id"):
            prefix += f"[链:{h['chain_id']}·{h.get('node_range', '')}] "
        lines.append(f"- {prefix}{name}: {body}")
    return lines


class ChainSurfacing:
    def __init__(self, config: dict):
        self.config = config
        self.chains = ChainStore(config)
        self.topics = TopicIndexStore(config)
        self.card_sf = CardSurfacing(config)
        self.enabled = bool((config.get("chains", {}) or {}).get("enabled", True))

    def _use_cards(self) -> bool:
        return self.card_sf.enabled

    def _chains_cfg(self) -> dict:
        return self.config.get("chains", {}) or {}

    def _resolve_topics_from_query(self, query: str) -> list[dict]:
        refs = extract_ref_mentions(query)
        found: list[dict] = []
        seen: set[str] = set()
        for ref in refs:
            t = self.topics.get(ref)
            if t and t.get("name") not in seen:
                found.append(t)
                seen.add(t.get("name", ""))

        if found:
            return found

        q = (query or "").lower()

        from card_store import LabelIndexStore

        topic_kw_map = build_topic_keyword_map(
            config=self.config,
            labels=LabelIndexStore(self.config).list_all(),
        )
        for ref_slug, kws in topic_kw_map.items():
            if any(_topic_keyword_matches(q, kw, self.config) for kw in kws):
                t = self.topics.get(ref_slug)
                if t and t.get("name") not in seen:
                    found.append(t)
                    seen.add(t.get("name", ""))

        if found:
            return found[:5]

        for t in self.topics.list_all():
            name = (t.get("name") or "").lower()
            ref = (t.get("ref") or "").lower()
            mode = resolve_surfacing_match_mode(self.config)
            if name and text_matches_query(q, name, mode):
                found.append(t)
            elif ref and text_matches_query(q, ref, mode):
                found.append(t)
        return found[:5]

    def _resolve_topics_from_chain_content(self, query: str) -> list[dict]:
        """Fallback: scan chain node titles/bodies → map to topic indexes."""
        if not (query or "").strip():
            return []
        mode = resolve_surfacing_match_mode(self.config)
        kws = expand_keywords(keywords_for_search(query, mode, config=self.config), self.config)
        hit_names: set[str] = set()
        for chain in self.chains.list_all():
            for node in chain.get("nodes") or []:
                searchable = f"{node.get('legacy_name', '')}\n{node.get('content', '')}"
                if not text_matches_query(searchable, query, mode, extra_keywords=kws):
                    continue
                for tn in node.get("topics") or []:
                    hit_names.add(str(tn))
        if not hit_names:
            return []
        found: list[dict] = []
        seen: set[str] = set()
        for t in self.topics.list_all():
            name = t.get("name", "")
            if name in hit_names and name not in seen:
                found.append(t)
                seen.add(name)
        return found[:5]

    def _augmented_query(self, query: str) -> str:
        session = get_surfacing_session(self.config)
        turns = session.get("recent_turns") or []
        if not turns:
            return query
        surf = self.config.get("surfacing", {}) or {}
        if not bool(surf.get("use_session_context", True)):
            return query
        n_turns = int(self._chains_cfg().get("continuity_context_turns", 3))
        weight = float((self.config.get("retrieval", {}) or {}).get("context_weight", 0.35))
        return augment_query_with_context(query, turns, n=n_turns, context_weight=weight)

    def _continuity_window(self, continuity: dict) -> tuple[str, int, int] | None:
        if not continuity:
            return None
        cid = str(continuity.get("chain_id") or "").strip()
        anchor = int(continuity.get("node_end") or 0)
        if not cid or anchor <= 0:
            return None
        if extraction_sort_mode(self.config) == "narrative":
            backfill, forward = narrative_window_bounds(self.config)
        else:
            backfill = int(self._chains_cfg().get("continuity_backfill_nodes", 1))
            forward = int(self._chains_cfg().get("continuity_forward_nodes", 2))
        lo = max(1, anchor - backfill)
        hi = anchor + forward
        return cid, lo, hi

    def _inject_continuity_entries(
        self,
        entries: list[dict],
        query: str,
        *,
        force: bool = False,
    ) -> list[dict]:
        """Bridge from last surfaced chain position for narrative continuity."""
        chains_cfg = self._chains_cfg()
        if not bool(chains_cfg.get("continuity_enabled", True)):
            return entries

        session = get_surfacing_session(self.config)
        continuity = session.get("continuity") or {}
        window = self._continuity_window(continuity)
        if not window:
            return entries

        cid, lo, hi = window
        chain = self.chains.get(cid)
        if not chain:
            return entries

        existing = {(e.get("chain_id"), int((e.get("node") or {}).get("index", 0))) for e in entries}
        anchor = int(continuity.get("node_end") or 0)
        entry_idxs = [int((e.get("node") or {}).get("index", 0)) for e in entries if e.get("chain_id") == cid]

        should_bridge = force or is_continuation_query(query)
        if not should_bridge and entry_idxs:
            should_bridge = any(abs(i - anchor) <= 3 for i in entry_idxs)
        if not should_bridge and not entries:
            should_bridge = True

        if not should_bridge:
            return entries

        ref = continuity.get("ref")
        topic_name = continuity.get("topic_name")
        for n in self.chains.get_nodes_slice(cid, lo, hi):
            idx = int(n.get("index", 0))
            key = (cid, idx)
            if key in existing:
                continue
            entries.append({
                "chain_id": cid,
                "chain": chain,
                "node": n,
                "topic_ref": ref,
                "topic_name": topic_name,
                "continuity_bridge": True,
            })
            existing.add(key)

        entries.sort(
            key=lambda e: ChainStore.node_sort_key(e.get("chain") or {}, e.get("node") or {}),
        )
        return entries

    def _collect_timeline_entries(
        self,
        query: str,
        topics: list[dict],
    ) -> list[dict]:
        """Gather unique nodes from all topic pointers, ready for global sort."""
        detail = is_detail_query(query, self.config)
        q_strip = (query or "").strip()
        augmented = self._augmented_query(query)
        node_map: dict[tuple[str, int], dict] = {}

        for topic in topics:
            ref = topic.get("ref")
            topic_name = topic.get("name")
            for ptr in topic.get("pointers") or []:
                cid = ptr.get("chain_id")
                if not cid:
                    continue
                ns = int(ptr.get("node_start", 1))
                ne = int(ptr.get("node_end", ns))
                chain = self.chains.get(cid)
                if not chain:
                    continue

                all_nodes = self.chains.get_nodes_slice(cid, ns, ne)
                if detail and q_strip:
                    matched = [n for n in all_nodes if _node_matches_query(n, q_strip, self.config)]
                    if not matched and augmented != q_strip:
                        matched = [n for n in all_nodes if _node_matches_query(n, augmented, self.config)]
                    nodes = _expand_contiguous(all_nodes, matched) if matched else all_nodes[:3]
                elif q_strip and not extract_ref_mentions(query):
                    matched = [n for n in all_nodes if _node_matches_query(n, q_strip, self.config)]
                    if not matched and augmented != q_strip:
                        matched = [n for n in all_nodes if _node_matches_query(n, augmented, self.config)]
                    if matched:
                        nodes = _expand_contiguous(all_nodes, matched)
                    else:
                        ranked = _rank_nodes_by_query(all_nodes, augmented or q_strip, self.config)
                        nodes = _expand_contiguous(all_nodes, ranked) if ranked else all_nodes[:3]
                else:
                    nodes = all_nodes[: int(self._chains_cfg().get("topic_fallback_tail_nodes", 4))]

                for n in nodes:
                    idx = int(n.get("index", 0))
                    key = (cid, idx)
                    if key not in node_map:
                        node_map[key] = {
                            "chain_id": cid,
                            "chain": chain,
                            "node": n,
                            "topic_ref": ref,
                            "topic_name": topic_name,
                        }
                    else:
                        existing = node_map[key]
                        if ref and not existing.get("topic_ref"):
                            existing["topic_ref"] = ref
                        if topic_name and not existing.get("topic_name"):
                            existing["topic_name"] = topic_name

        entries = list(node_map.values())
        entries.sort(
            key=lambda e: ChainStore.node_sort_key(e.get("chain") or {}, e.get("node") or {}),
        )
        return self._inject_continuity_entries(entries, query)

    def _surface_continuity_only(self, query: str) -> list[dict]:
        """Fallback: no topic hit, extend from last chain anchor."""
        entries = self._inject_continuity_entries([], query, force=True)
        if not entries:
            return []
        if extraction_sort_mode(self.config) == "timeline":
            return self._pack_timeline_hit(entries, query, continuity_only=True)
        anchor = self._pick_anchor_index(entries, query)
        return self._pack_narrative_hit(entries, anchor, query, continuity_only=True)

    def _pick_anchor_index(self, entries: list[dict], query: str) -> int:
        """Choose the best anchor node within a candidate set."""
        if not entries:
            return 1
        best_idx = int((entries[0].get("node") or {}).get("index", 1))
        best_score = -1
        for ent in entries:
            n = ent.get("node") or {}
            idx = int(n.get("index", 0))
            score = 0
            if (query or "").strip() and _node_matches_query(n, query, self.config):
                score += 20
            if score > best_score:
                best_score = score
                best_idx = idx
        if best_score > 0:
            return best_idx
        mid = entries[len(entries) // 2]
        return int((mid.get("node") or {}).get("index", best_idx))

    def _entries_for_anchor_window(
        self,
        chain_id: str,
        anchor_idx: int,
        *,
        topic_ref: str | None = None,
        topic_name: str | None = None,
    ) -> list[dict]:
        before, after = narrative_window_bounds(self.config)
        lo = max(1, anchor_idx - before)
        hi = anchor_idx + after
        chain = self.chains.get(chain_id)
        if not chain:
            return []
        entries: list[dict] = []
        for n in self.chains.get_nodes_slice(chain_id, lo, hi):
            entries.append({
                "chain_id": chain_id,
                "chain": chain,
                "node": n,
                "topic_ref": topic_ref,
                "topic_name": topic_name,
            })
        return entries

    def _find_best_anchor(self, query: str, topics: list[dict]) -> dict | None:
        q_strip = (query or "").strip()
        augmented = self._augmented_query(query)
        best: dict | None = None
        best_score = -1

        for topic in topics:
            ref = topic.get("ref")
            topic_name = topic.get("name")
            for ptr in topic.get("pointers") or []:
                cid = ptr.get("chain_id")
                if not cid:
                    continue
                ns = int(ptr.get("node_start", 1))
                ne = int(ptr.get("node_end", ns))
                chain = self.chains.get(cid)
                if not chain:
                    continue
                for n in self.chains.get_nodes_slice(cid, ns, ne):
                    score = _score_node_for_query(
                        n, q_strip, self.config, augmented=augmented,
                    )
                    idx = int(n.get("index", 0))
                    if score > best_score:
                        best_score = score
                        best = {
                            "chain_id": cid,
                            "chain": chain,
                            "node": n,
                            "topic_ref": ref,
                            "topic_name": topic_name,
                            "match_score": score,
                        }

        if best and best_score > 0:
            return best
        return None

    def _pack_narrative_hit(
        self,
        entries: list[dict],
        anchor_idx: int,
        query: str,
        *,
        continuity_only: bool = False,
    ) -> list[dict]:
        if not entries:
            return []

        anchor_ent = next(
            (e for e in entries if int((e.get("node") or {}).get("index", 0)) == anchor_idx),
            entries[len(entries) // 2],
        )
        n = anchor_ent.get("node") or {}
        cid = str(anchor_ent.get("chain_id") or "")
        about = _narrative_about(anchor_ent)
        legacy_name = n.get("legacy_name") or about

        max_chars = int(self._chains_cfg().get("narrative_max_chars", 2400))
        text = _format_narrative_dialogue(entries, max_chars=max_chars)
        if not text:
            return []

        idxs = [int(e["node"]["index"]) for e in entries if e.get("node", {}).get("index")]
        refs = sorted({e.get("topic_ref") for e in entries if e.get("topic_ref")})
        timeline_nodes = _build_timeline_nodes(entries)
        anchor_preview = _node_preview(n, 220)
        before, after = narrative_window_bounds(self.config)

        return [{
            "id": f"narrative:{cid}:{min(idxs)}-{max(idxs)}",
            "name": legacy_name,
            "about": about,
            "content": text,
            "preview": anchor_preview,
            "retrieval_score": 1.0,
            "chain_id": cid,
            "chain_ids": [cid],
            "anchor_node": anchor_idx,
            "node_range": f"{min(idxs)}-{max(idxs)}" if idxs else "",
            "node_count": len(entries),
            "timeline_nodes": timeline_nodes,
            "context_window": {"before": before, "after": after},
            "ref_match": refs[0] if len(refs) == 1 else None,
            "ref_matches": refs,
            "vector_match": False,
            "surface_mode": "continuity" if continuity_only else "narrative",
            "extraction_sort": "narrative",
            "continuity_bridge": any(e.get("continuity_bridge") for e in entries),
        }]

    def _surface_narrative(self, query: str, limit: int) -> list[dict]:
        """Anchor-based natural surfacing: about X + dialogue excerpt, nodes for ordering only."""
        session = get_surfacing_session(self.config)
        continuity = session.get("continuity") or {}

        if is_generic_greeting(query) and not continuity:
            return []

        augmented = self._augmented_query(query)
        topics = self._resolve_topics_from_query(query)
        if not topics:
            topics = self._resolve_topics_from_query(augmented)
        if not topics:
            topics = self._resolve_topics_from_chain_content(query)
        if not topics:
            topics = self._resolve_topics_from_chain_content(augmented)

        # Fresh keyword/title match always beats stale continuity anchor.
        anchor_info = self._find_best_anchor(query, topics) if topics else None
        if anchor_info and int(anchor_info.get("match_score", 0)) > 0:
            idx = int(anchor_info["node"]["index"])
            entries = self._entries_for_anchor_window(
                anchor_info["chain_id"],
                idx,
                topic_ref=anchor_info.get("topic_ref"),
                topic_name=anchor_info.get("topic_name"),
            )
            if entries:
                return self._pack_narrative_hit(entries, idx, query)

        if is_continuation_query(query) and continuity:
            window = self._continuity_window(continuity)
            if window:
                cid, lo, hi = window
                chain = self.chains.get(cid)
                if chain:
                    entries = []
                    ref = continuity.get("ref")
                    topic_name = continuity.get("topic_name")
                    for n in self.chains.get_nodes_slice(cid, lo, hi):
                        entries.append({
                            "chain_id": cid,
                            "chain": chain,
                            "node": n,
                            "topic_ref": ref,
                            "topic_name": topic_name,
                            "continuity_bridge": True,
                        })
                    anchor = int(continuity.get("node_end") or lo)
                    return self._pack_narrative_hit(
                        entries, anchor, query, continuity_only=True,
                    )

        return self._surface_continuity_only(query)

    def _pack_timeline_hit(
        self,
        entries: list[dict],
        query: str,
        *,
        continuity_only: bool = False,
    ) -> list[dict]:
        if not entries:
            return []

        max_nodes = int(self._chains_cfg().get("timeline_max_nodes", 12))
        entries = entries[:max_nodes]

        max_chars = int(self._chains_cfg().get("timeline_max_chars", 3200))
        text = self.chains.format_timeline_nodes(entries, max_chars=max_chars)
        if not text:
            return []

        refs = sorted({e.get("topic_ref") for e in entries if e.get("topic_ref")})
        chain_ids = sorted({e.get("chain_id") for e in entries if e.get("chain_id")})
        idxs = [int(e["node"]["index"]) for e in entries if e.get("node", {}).get("index")]
        bridged = any(e.get("continuity_bridge") for e in entries)
        timeline_nodes = _build_timeline_nodes(entries)
        display_name = _timeline_hit_name(entries, continuity_only=continuity_only)
        preview_parts = [
            f"「{n['name']}」{n['preview'][:100]}"
            for n in timeline_nodes[:3]
            if n.get("preview")
        ]
        preview = " · ".join(preview_parts)
        if len(preview) > 280:
            preview = preview[:280] + "…"

        return [{
            "id": f"timeline:{'-'.join(chain_ids)}:{min(idxs)}-{max(idxs)}",
            "name": display_name,
            "content": text,
            "preview": preview or text[:240],
            "retrieval_score": 1.0,
            "chain_id": chain_ids[0] if len(chain_ids) == 1 else None,
            "chain_ids": chain_ids,
            "node_range": f"{min(idxs)}-{max(idxs)}" if idxs else "",
            "node_count": len(entries),
            "timeline_nodes": timeline_nodes,
            "ref_match": refs[0] if len(refs) == 1 else None,
            "ref_matches": refs,
            "vector_match": False,
            "surface_mode": "continuity" if continuity_only else "timeline",
            "extraction_sort": "timeline",
            "continuity_bridge": bridged,
        }]

    def _entries_from_query_hits(self, raw_hits: list[dict]) -> list[dict]:
        """Build timeline entries from active_memory_query hits."""
        entries: list[dict] = []
        seen: set[tuple[str, int]] = set()
        for h in raw_hits:
            cid = h.get("chain_id")
            idx = h.get("node_index")
            if not cid or idx is None:
                continue
            key = (str(cid), int(idx))
            if key in seen:
                continue
            chain = self.chains.get(str(cid))
            if not chain:
                continue
            node = next(
                (n for n in (chain.get("nodes") or []) if int(n.get("index", 0)) == int(idx)),
                None,
            )
            if not node:
                continue
            seen.add(key)
            entries.append({
                "chain_id": cid,
                "chain": chain,
                "node": node,
                "topic_ref": (h.get("topics") or [None])[0] if h.get("topics") else None,
                "topic_name": h.get("title"),
                "fuzzy_scan": True,
            })
        entries.sort(
            key=lambda e: ChainStore.node_sort_key(e.get("chain") or {}, e.get("node") or {}),
        )
        return entries

    def _surface_timeline(self, query: str, limit: int) -> list[dict]:
        if is_generic_greeting(query) and not get_surfacing_session(self.config).get("continuity"):
            return []
        augmented = self._augmented_query(query)
        topics = self._resolve_topics_from_query(augmented)
        if not topics:
            topics = self._resolve_topics_from_query(query)
        if not topics:
            topics = self._resolve_topics_from_chain_content(augmented)
        if not topics:
            topics = self._resolve_topics_from_chain_content(query)

        if topics:
            entries = self._collect_timeline_entries(query, topics)
            if entries:
                return self._pack_timeline_hit(entries, query)

        return self._surface_continuity_only(query)

    def _surface_by_topic(self, query: str, limit: int) -> list[dict]:
        """Legacy: one excerpt per topic pointer (grouped by topic)."""
        topics = self._resolve_topics_from_query(query)
        if not topics:
            return []

        detail = is_detail_query(query, self.config)
        hits: list[dict] = []

        for topic in topics:
            for ptr in topic.get("pointers") or []:
                cid = ptr.get("chain_id")
                ns = int(ptr.get("node_start", 1))
                ne = int(ptr.get("node_end", ns))
                if not cid:
                    continue

                nodes = self.chains.get_nodes_slice(cid, ns, ne)
                if detail and query.strip():
                    matched = [n for n in nodes if _node_matches_query(n, query, self.config)]
                    nodes = matched or nodes[:2]
                elif query.strip() and not extract_ref_mentions(query):
                    matched = [n for n in nodes if _node_matches_query(n, query, self.config)]
                    nodes = _expand_contiguous(nodes, matched) if matched else nodes

                text = self.chains.format_nodes_list(cid, nodes, max_chars=2000)
                if not text:
                    continue

                idxs = [int(n.get("index", 0)) for n in nodes if n.get("index")]
                nr = f"{min(idxs)}-{max(idxs)}" if idxs else f"{ns}-{ne}"

                ref = topic.get("ref")
                hit_name = ptr.get("label") or topic.get("name")
                node_meta = []
                for n in nodes:
                    idx = int(n.get("index", 0))
                    node_meta.append({
                        "bucket_id": str(n.get("legacy_bucket_id") or f"chain:{cid}:{idx}"),
                        "chain_id": cid,
                        "node_index": idx,
                        "name": n.get("legacy_name") or f"节点{idx}",
                        "topic_ref": ref,
                        "topic_name": topic.get("name"),
                        "preview": _node_preview(n),
                    })
                hits.append({
                    "id": f"chain:{cid}:{nr}",
                    "name": hit_name,
                    "content": text,
                    "preview": (text[:240] + "…") if len(text) > 240 else text,
                    "retrieval_score": 1.0,
                    "chain_id": cid,
                    "node_range": nr,
                    "node_count": len(nodes),
                    "timeline_nodes": node_meta,
                    "ref_match": ref,
                    "vector_match": False,
                    "surface_mode": "detail" if detail else "narrative",
                    "extraction_sort": "by_topic",
                })
                if len(hits) >= limit:
                    return hits
        return hits

    def surface_from_topics(self, query: str, limit: int = 3) -> list[dict]:
        """Pull chain excerpts via v3 cards or legacy topic indexes."""
        if not self.enabled:
            return []

        if self._use_cards():
            session = get_surfacing_session(self.config)
            augmented = self._augmented_query(query)
            policy = self.card_sf.surface_with_policy(
                query,
                augmented=augmented,
                continuity=session.get("continuity"),
                is_continuation=is_continuation_query(query),
                is_greeting=is_generic_greeting(query),
                surface_state=session.get("surface_state"),
                message_count=int(session.get("message_count") or 0),
            )
            self.config.setdefault("surfacing_session", session)
            session["_surface_policy"] = policy
            hits = policy.get("hits") or []
            if hits:
                return hits[:1]

        mode = extraction_sort_mode(self.config)
        if mode == "timeline":
            hit = self._surface_timeline(query, limit)
            return hit[:1] if hit else []
        if mode == "narrative":
            hit = self._surface_narrative(query, limit)
            return hit[:1] if hit else []

        return self._surface_by_topic(query, limit)

    async def surfacing_search(
        self,
        bucket_mgr: "BucketManager",
        query: str,
        limit: int,
        config: dict,
    ) -> list[dict]:
        """Chain-first surfacing; fuzzy text scan; vector last."""
        self.config = config
        chain_hits = self.surface_from_topics(query, limit=limit)
        if chain_hits:
            pack_mode = extraction_sort_mode(config)
            if pack_mode in ("timeline", "narrative"):
                if self._use_cards() and any(
                    h.get("surface_mode") == "timeline_tail" for h in chain_hits[1:]
                ):
                    return chain_hits[:2]
                return chain_hits[:1]
            return chain_hits[:limit]

        chains_cfg = config.get("chains", {}) or {}
        if bool(chains_cfg.get("surfacing_fuzzy_fallback", True)) and not (
            is_generic_greeting(query) and not get_surfacing_session(self.config).get("continuity")
        ):
            try:
                from memory_query import active_memory_query

                max_nodes = int(chains_cfg.get("timeline_max_nodes", 12))
                raw = await active_memory_query(
                    query,
                    config,
                    bucket_mgr,
                    None,
                    limit=max_nodes,
                    match_mode="fuzzy",
                )
                entries = self._entries_from_query_hits(raw)
                if entries:
                    pack_mode = extraction_sort_mode(config)
                    if pack_mode == "timeline":
                        hit = self._pack_timeline_hit(entries, query)
                    else:
                        anchor = self._pick_anchor_index(entries, query)
                        cid = str(entries[0].get("chain_id") or "")
                        topic_ref = entries[0].get("topic_ref")
                        topic_name = entries[0].get("topic_name")
                        window_entries = self._entries_for_anchor_window(
                            cid, anchor, topic_ref=topic_ref, topic_name=topic_name,
                        ) or entries[:3]
                        hit = self._pack_narrative_hit(window_entries, anchor, query)
                    if hit:
                        score = float(
                            (config.get("surfacing", {}) or {}).get("chain_text_match_score", 0.92)
                        )
                        hit[0]["retrieval_score"] = score
                        hit[0]["surface_mode"] = "fuzzy_scan"
                        return hit[:1]
            except Exception as e:
                logger.warning(f"surfacing fuzzy fallback failed: {e}")

        from ref_resolver import surfacing_search_with_refs

        return await surfacing_search_with_refs(bucket_mgr, query, limit, config)
