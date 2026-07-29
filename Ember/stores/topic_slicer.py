# ============================================================
# Module: Topic Slicer (topic_slicer.py)
# v3: full chain → LLM (deepseek-v4-pro) → memory cards + label index.
# ============================================================

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from ember_embedding import EmberEmbeddingStore

from openai import APIConnectionError, APITimeoutError, AsyncOpenAI

from card_store import CardStore, LabelIndexStore, VALID_CATEGORIES, slugify_label
from chain_store import ChainStore, chain_memory_group_id
from env_config import resolve_api_key
from utils import load_config, now_iso, MemoryImmutableError

logger = logging.getLogger("ember.topic_slicer")

RULES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "topic_slicing_rules.md")


def _slice_cache_path(config: dict, chain_id: str) -> str:
    base = os.path.join(config.get("buckets_dir", "buckets"), "cards", "_slice_cache")
    os.makedirs(base, exist_ok=True)
    safe = re.sub(r"[^\w\-]", "", str(chain_id))
    return os.path.join(base, f"{safe}.json")


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _load_rules() -> str:
    if os.path.isfile(RULES_PATH):
        with open(RULES_PATH, "r", encoding="utf-8") as f:
            return f.read()
    return "按节点顺序切分记忆卡片，输出 JSON。"


def _format_chain_for_llm(chain: dict, *, max_node_chars: int = 0) -> str:
    lines = [
        f"chain_id: {chain.get('id', '')}",
        f"title: {chain.get('title', '')}",
        f"summary: {(chain.get('summary') or '')[:500]}",
        "",
        "nodes:",
    ]
    for n in sorted(chain.get("nodes") or [], key=lambda x: int(x.get("index", 0))):
        idx = n.get("index")
        topics = ", ".join(n.get("topics") or [])
        content = (n.get("content") or "").strip()
        if max_node_chars > 0 and len(content) > max_node_chars:
            content = content[:max_node_chars] + "\n…[truncated]"
        lines.append(f"--- node {idx} (topics: {topics}) ---")
        lines.append(content)
        lines.append("")
    return "\n".join(lines)


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def _batch_node_indices(batch_nodes: list[dict]) -> list[int]:
    return sorted(
        int(n["index"])
        for n in batch_nodes
        if n.get("index") is not None
    )


def _mechanical_cards(
    batch_nodes: list[dict],
    chain: dict,
    max_nodes: int,
) -> list[dict]:
    """Fallback: contiguous node chunks when LLM output is unusable."""
    indices = _batch_node_indices(batch_nodes)
    if not indices:
        return []
    title_base = str(chain.get("title") or "未分类").strip() or "未分类"
    cards: list[dict] = []
    step = max(1, int(max_nodes or 6))
    for part_i, i in enumerate(range(0, len(indices), step)):
        chunk = indices[i : i + step]
        cards.append({
            "title": title_base if part_i == 0 else f"{title_base} ·{part_i + 1}",
            "summary": f"节点 {chunk[0]}–{chunk[-1]}（机械切片）",
            "category": "未分类",
            "topic_labels": ["未分类"],
            "node_start": chunk[0],
            "node_end": chunk[-1],
            "node_order": chunk,
        })
    return cards


def _normalize_llm_cards(
    parsed: dict,
    batch_nodes: list[dict],
    chain: dict,
    max_nodes: int,
) -> list[dict]:
    """Coerce varied LLM JSON shapes into slice cards with node_start/end."""
    batch_indices = set(_batch_node_indices(batch_nodes))
    cards_raw = parsed.get("cards") or []
    if not cards_raw and isinstance(parsed.get("nodes"), list):
        cards_raw = parsed["nodes"]

    if cards_raw and all(isinstance(c, dict) and "node_id" in c for c in cards_raw):
        entries: list[tuple[int, str]] = []
        for c in cards_raw:
            try:
                nid = int(c.get("node_id"))
            except (TypeError, ValueError):
                continue
            if nid not in batch_indices:
                continue
            text = str(c.get("text") or c.get("content") or "").strip()
            entries.append((nid, text[:300]))
        entries.sort(key=lambda x: x[0])
        if entries:
            out: list[dict] = []
            title_base = str(chain.get("title") or "未分类").strip() or "未分类"
            step = max(1, int(max_nodes or 6))
            for part_i, i in enumerate(range(0, len(entries), step)):
                chunk = entries[i : i + step]
                ids = [e[0] for e in chunk]
                out.append({
                    "title": title_base if part_i == 0 else f"{title_base} ·{part_i + 1}",
                    "summary": chunk[0][1] or f"节点 {ids[0]}–{ids[-1]}",
                    "category": "未分类",
                    "topic_labels": ["未分类"],
                    "node_start": ids[0],
                    "node_end": ids[-1],
                    "node_order": ids,
                })
            return out

    normalized: list[dict] = []
    for c in cards_raw:
        if not isinstance(c, dict):
            continue
        order_raw = c.get("node_order")
        start_raw = c.get("node_start")
        end_raw = c.get("node_end")
        if start_raw is None and c.get("node_id") is not None:
            try:
                nid = int(c["node_id"])
                start_raw = end_raw = nid
                order_raw = [nid]
            except (TypeError, ValueError):
                continue
        try:
            if order_raw:
                order = [int(x) for x in order_raw]
                start = int(start_raw if start_raw is not None else min(order))
                end = int(end_raw if end_raw is not None else max(order))
            else:
                start = int(start_raw)
                end = int(end_raw)
                order = list(range(start, end + 1))
        except (TypeError, ValueError):
            continue
        normalized.append({
            **c,
            "title": c.get("title") or str(chain.get("title") or "未分类"),
            "summary": c.get("summary") or c.get("text") or c.get("content") or "",
            "category": c.get("category") or "未分类",
            "topic_labels": c.get("topic_labels") or ["未分类"],
            "node_start": start,
            "node_end": end,
            "node_order": order,
        })
    if normalized:
        return normalized
    return _mechanical_cards(batch_nodes, chain, max_nodes)


def _validate_cards(cards_raw: list[dict], node_indices: set[int]) -> list[str]:
    errors: list[str] = []
    seen: set[int] = set()
    ranges: list[tuple[int, int, str]] = []
    for i, c in enumerate(cards_raw):
        title = c.get("title") or f"card_{i}"
        try:
            start = int(c.get("node_start", 0))
            end = int(c.get("node_end", 0))
        except (TypeError, ValueError):
            errors.append(f"{title}: invalid node_start/end")
            continue
        order = [int(x) for x in (c.get("node_order") or list(range(start, end + 1)))]
        if start > end:
            errors.append(f"{title}: node_start > node_end")
        for idx in order:
            if idx in seen:
                errors.append(f"{title}: duplicate node {idx}")
            seen.add(idx)
        ranges.append((start, end, title))
    missing = node_indices - seen
    if missing:
        errors.append(f"uncovered nodes: {sorted(missing)}")
    extra = seen - node_indices
    if extra:
        errors.append(f"unknown nodes: {sorted(extra)}")
    ranges.sort(key=lambda r: r[0])
    for j in range(1, len(ranges)):
        prev_end = ranges[j - 1][1]
        cur_start = ranges[j][0]
        if cur_start != prev_end + 1:
            errors.append(
                f"gap/overlap between {ranges[j-1][2]} (ends {prev_end}) "
                f"and {ranges[j][2]} (starts {cur_start})"
            )
    return errors


def _card_node_count(card: dict) -> int:
    try:
        start = int(card.get("node_start", 0))
        end = int(card.get("node_end", 0))
    except (TypeError, ValueError):
        return 0
    order = card.get("node_order")
    if order:
        return len(order)
    return max(0, end - start + 1)


def _split_oversized_cards(
    cards_raw: list[dict],
    segment_groups: list[dict],
    max_nodes: int,
) -> tuple[list[dict], list[dict], list[str]]:
    """Mechanically split cards that exceed max_nodes into contiguous segments."""
    if max_nodes <= 0:
        return cards_raw, segment_groups, []

    title_to_group: dict[str, str] = {}
    for sg in segment_groups or []:
        gk = str(sg.get("group_key") or "default")
        for t in sg.get("card_titles") or []:
            title_to_group[str(t).strip()] = gk

    warnings: list[str] = []
    out: list[dict] = []
    group_titles: dict[str, list[str]] = {}

    for card in sorted(cards_raw, key=lambda c: int(c.get("node_start") or 0)):
        try:
            start = int(card.get("node_start"))
            end = int(card.get("node_end"))
        except (TypeError, ValueError):
            warnings.append(f"skip invalid card: {card.get('title') or '?'}")
            continue
        order = [int(x) for x in (card.get("node_order") or list(range(start, end + 1)))]
        base_title = str(card.get("title") or "未分类").strip()
        group_key = title_to_group.get(base_title) or f"seg-{start}-{end}"

        if len(order) <= max_nodes:
            out.append(card)
            group_titles.setdefault(group_key, []).append(base_title)
            continue

        warnings.append(
            f"{base_title}: {len(order)} nodes merged — auto-split into chunks of ≤{max_nodes}"
        )
        chunks: list[tuple[int, int, list[int]]] = []
        for i in range(0, len(order), max_nodes):
            chunk_order = order[i : i + max_nodes]
            chunks.append((chunk_order[0], chunk_order[-1], chunk_order))

        part_titles: list[str] = []
        for part_i, (cs, ce, co) in enumerate(chunks):
            part_title = base_title if part_i == 0 else f"{base_title} ·{part_i + 1}"
            child = dict(card)
            child["node_start"] = cs
            child["node_end"] = ce
            child["node_order"] = co
            child["title"] = part_title
            if part_i > 0:
                child["summary"] = (
                    f"{str(card.get('summary') or '').strip()}（续 · 节点 {cs}–{ce}）"
                )
            beats = card.get("beats") or []
            child["beats"] = [
                b
                for b in beats
                if cs <= int(b.get("node_index", 0)) <= ce
            ]
            nt = card.get("node_topics") or {}
            child["node_topics"] = {
                str(k): v for k, v in nt.items() if cs <= int(k) <= ce
            }
            out.append(child)
            part_titles.append(part_title)
        group_titles[group_key] = part_titles

    rebuilt = [
        {"group_key": gk, "card_titles": titles}
        for gk, titles in group_titles.items()
    ]
    return out, rebuilt, warnings


def _group_key(chain_id: str, group_key: str) -> str:
    gk = slugify_label(group_key) if group_key else "default"
    return f"{chain_id}:{gk}"


def _build_card_records(
    chain_id: str,
    cards_raw: list[dict],
    segment_groups: list[dict],
    card_store: CardStore,
    *,
    memory_group_id: str | None = None,
) -> list[dict]:
    title_to_group: dict[str, str] = {}
    for sg in segment_groups or []:
        gk = sg.get("group_key") or "default"
        for t in sg.get("card_titles") or []:
            title_to_group[str(t).strip()] = gk

    sorted_raw = sorted(
        cards_raw,
        key=lambda c: int(c.get("node_start") or 0),
    )

    records: list[dict] = []
    for raw in sorted_raw:
        title = str(raw.get("title") or "未分类片段").strip()
        node_start = int(raw.get("node_start"))
        node_end = int(raw.get("node_end"))
        node_order = [int(x) for x in (raw.get("node_order") or list(range(node_start, node_end + 1)))]
        cat = str(raw.get("category") or "未分类").strip()
        if cat not in VALID_CATEGORIES:
            cat = "未分类"
        gk = title_to_group.get(title) or f"seg-{node_start}-{node_end}"
        rec = {
            "chain_id": chain_id,
            "memory_group_id": memory_group_id,
            "segment_group": _group_key(chain_id, gk),
            "node_start": node_start,
            "node_end": node_end,
            "node_order": node_order,
            "title": title,
            "summary": str(raw.get("summary") or "").strip(),
            "excerpt": card_store.build_excerpt(chain_id, node_order),
            "topic_labels": list(dict.fromkeys(str(x).strip() for x in (raw.get("topic_labels") or []) if str(x).strip())),
            "category": cat,
            "aliases": list(dict.fromkeys(str(x).strip() for x in (raw.get("aliases") or []) if str(x).strip())),
            "ref": raw.get("ref"),
            "beats": raw.get("beats") or [],
            "node_topics": raw.get("node_topics") or {},
            "timeline_order": node_start,
        }
        records.append(rec)

    by_group: dict[str, list[dict]] = {}
    for rec in records:
        by_group.setdefault(rec["segment_group"], []).append(rec)
    for group, group_cards in by_group.items():
        group_cards.sort(key=lambda c: int(c.get("node_start") or 0))
        total = len(group_cards)
        for i, rec in enumerate(group_cards):
            rec["segment_index"] = i + 1
            rec["segment_total"] = total
            rec["prev_card_id"] = None
            rec["next_card_id"] = None

    return records


def _link_card_ids(records: list[dict], id_by_key: dict[tuple[str, int], str]) -> None:
    by_group: dict[str, list[dict]] = {}
    for rec in records:
        by_group.setdefault(rec["segment_group"], []).append(rec)
    for group_cards in by_group.values():
        group_cards.sort(key=lambda c: int(c.get("segment_index") or 0))
        for i, rec in enumerate(group_cards):
            sg = rec["segment_group"]
            si = int(rec["segment_index"])
            if i > 0:
                prev_si = int(group_cards[i - 1]["segment_index"])
                rec["prev_card_id"] = id_by_key.get((sg, prev_si))
            if i < len(group_cards) - 1:
                next_si = int(group_cards[i + 1]["segment_index"])
                rec["next_card_id"] = id_by_key.get((sg, next_si))


def _apply_node_topics(chain: dict, records: list[dict]) -> dict:
    nodes = chain.get("nodes") or []
    merged: dict[int, list[str]] = {}
    for rec in records:
        nt = rec.get("node_topics") or {}
        for k, tags in nt.items():
            try:
                idx = int(k)
            except (TypeError, ValueError):
                continue
            merged[idx] = list(dict.fromkeys(str(t).strip() for t in tags if str(t).strip()))
    for n in nodes:
        idx = int(n.get("index", 0))
        if idx in merged:
            n["topics"] = merged[idx]
    return chain


class TopicSlicer:
    def __init__(
        self,
        config: dict | None = None,
        *,
        ember_embedding: "EmberEmbeddingStore | None" = None,
    ):
        self.config = config or load_config()
        self.ember_embedding = ember_embedding
        ts = self.config.get("topic_slicing") or {}
        self.model = ts.get("model", "deepseek-v4-pro")
        self.base_url = ts.get("base_url") or (self.config.get("dehydration") or {}).get(
            "base_url", "https://api.deepseek.com/v1"
        )
        self.api_key = resolve_api_key(self.config)
        self.max_tokens = int(ts.get("max_tokens", 8192))
        self.temperature = float(ts.get("temperature", 0.2))
        self.timeout = float(ts.get("timeout_seconds", 600))
        # v4-pro defaults to thinking mode — slow for structured JSON slicing.
        self.thinking_enabled = bool(ts.get("thinking_enabled", False))
        self.max_nodes_per_card = int(ts.get("max_nodes_per_card", 6))
        self.auto_split_oversized = bool(ts.get("auto_split_oversized", True))
        self.slice_window_nodes = int(ts.get("slice_window_nodes", 8))
        self.node_content_max_chars = int(ts.get("node_content_max_chars", 2500))
        self.client = (
            AsyncOpenAI(api_key=self.api_key, base_url=self.base_url, timeout=self.timeout)
            if self.api_key
            else None
        )
        self.chains = ChainStore(self.config)
        self.cards = CardStore(self.config)
        self.labels = LabelIndexStore(self.config)

    async def _embed_card(self, card_id: str, rec: dict) -> None:
        if not self.ember_embedding:
            return
        try:
            title = str(rec.get("title") or "")
            summary = str(rec.get("summary") or "")
            labels = ", ".join(str(l) for l in (rec.get("topic_labels") or []))
            text = f"{title}\n{summary}\n{labels}"
            ok = await self.ember_embedding.generate_and_store(card_id, "card", text)
            if not ok:
                logger.warning("card embedding failed for %s", card_id)
        except Exception as e:
            logger.warning("card embedding failed for %s: %s", card_id, e)

    async def _call_slicer_llm(self, system: str, user_payload: str) -> str:
        extra_body: dict[str, Any] = {
            "thinking": {"type": "enabled" if self.thinking_enabled else "disabled"},
        }
        _log(
            f"[topic_slicer] calling {self.model} "
            f"(nodes payload ~{len(user_payload)} chars, thinking={self.thinking_enabled}, "
            f"timeout={self.timeout}s)…"
        )
        t0 = time.monotonic()
        try:
            resp = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_payload},
                ],
                max_tokens=self.max_tokens,
                temperature=self.temperature,
                response_format={"type": "json_object"},
                extra_body=extra_body,
            )
        except APITimeoutError as e:
            raise RuntimeError(
                f"topic slicer timed out after {self.timeout}s — "
                f"retry with topic_slicing.timeout_seconds or topic_slicing.thinking_enabled: false"
            ) from e
        except APIConnectionError as e:
            raise RuntimeError(
                f"topic slicer connection failed ({self.base_url}): {e}"
            ) from e
        elapsed = time.monotonic() - t0
        raw_text = (resp.choices[0].message.content or "").strip()
        _log(f"[topic_slicer] LLM done in {elapsed:.1f}s, response ~{len(raw_text)} chars")
        if not raw_text:
            raise RuntimeError(
                f"topic slicer returned empty content (model={self.model}); "
                "try topic_slicing.thinking_enabled: true or a different model"
            )
        return raw_text

    async def _fetch_slice_parsed(
        self,
        chain: dict,
        batch_nodes: list[dict],
        system: str,
        *,
        cache_path: str,
        use_cache: bool,
        batch_label: str = "",
    ) -> tuple[list[dict], list[dict]]:
        chain_for_slice = {**chain, "nodes": batch_nodes}
        user_payload = _format_chain_for_llm(
            chain_for_slice, max_node_chars=self.node_content_max_chars
        )
        raw_text = ""
        if use_cache and os.path.isfile(cache_path):
            _log(f"[topic_slicer] loading cached response from {cache_path}")
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            raw_text = cached.get("raw_text") or ""
        if not raw_text:
            call_system = system
            if batch_label:
                call_system = f"{system}\n\n{batch_label}"
            raw_text = await self._call_slicer_llm(call_system, user_payload)
            try:
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(
                        {
                            "chain_id": chain.get("id"),
                            "model": self.model,
                            "thinking_enabled": self.thinking_enabled,
                            "raw_text": raw_text,
                            "cached_at": now_iso(),
                        },
                        f,
                        ensure_ascii=False,
                        indent=2,
                    )
            except OSError as e:
                logger.warning("slice cache write failed: %s", e)
        try:
            parsed = _extract_json(raw_text)
        except json.JSONDecodeError as e:
            if len(batch_nodes) > 1:
                mid = len(batch_nodes) // 2
                _log(
                    f"[topic_slicer] JSON parse failed ({e}); "
                    f"splitting batch of {len(batch_nodes)} nodes in half"
                )
                left_cards, left_groups = await self._fetch_slice_parsed(
                    chain,
                    batch_nodes[:mid],
                    system,
                    cache_path=cache_path.replace(".json", "_a.json"),
                    use_cache=False,
                    batch_label=batch_label,
                )
                right_cards, right_groups = await self._fetch_slice_parsed(
                    chain,
                    batch_nodes[mid:],
                    system,
                    cache_path=cache_path.replace(".json", "_b.json"),
                    use_cache=False,
                    batch_label=batch_label,
                )
                return left_cards + right_cards, left_groups + right_groups
            logger.warning("slice JSON parse failed, mechanical fallback: %s", e)
            return _mechanical_cards(
                batch_nodes, chain, self.max_nodes_per_card
            ), []
        cards = _normalize_llm_cards(
            parsed, batch_nodes, chain, self.max_nodes_per_card
        )
        return cards, parsed.get("segment_groups") or []

    async def slice_chain(
        self,
        chain_id: str,
        *,
        apply: bool = False,
        use_cache: bool = False,
        preserve_recent_turns: int = 0,
    ) -> dict[str, Any]:
        chain = self.chains.get(chain_id)
        if not chain:
            raise ValueError(f"chain not found: {chain_id}")
        if not self.client:
            raise RuntimeError("topic slicer API unavailable — set REVERIE_API_KEY")

        all_nodes = sorted(
            chain.get("nodes") or [],
            key=lambda n: int(n.get("index", 0)),
        )
        keep = max(0, int(preserve_recent_turns or 0))
        tail_nodes: list[dict] = []
        slice_nodes = all_nodes
        context_tail_from_node: int | None = None
        if keep > 0 and len(all_nodes) > keep:
            slice_nodes = all_nodes[:-keep]
            tail_nodes = all_nodes[-keep:]
            context_tail_from_node = int(tail_nodes[0].get("index") or 0)

        if not slice_nodes:
            return {
                "chain_id": chain_id,
                "model": self.model,
                "storage_mode": "full",
                "preserve_recent_turns": keep,
                "context_tail_from_node": context_tail_from_node,
                "validation_errors": [],
                "split_warnings": [],
                "cards": [],
                "apply": apply,
            }

        nodes = slice_nodes
        node_indices = {int(n["index"]) for n in nodes if n.get("index") is not None}
        rules = _load_rules()
        system = (
            "你是 Reverie 记忆系统的对话切片器。严格遵循规则文档，只输出一个 JSON 对象。\n\n"
            + rules
        )

        cache_path = _slice_cache_path(self.config, chain_id)
        if keep > 0:
            cache_path = cache_path.replace(".json", f"_tail{keep}.json")

        sorted_nodes = sorted(slice_nodes, key=lambda n: int(n.get("index", 0)))
        window = self.slice_window_nodes
        batches: list[list[dict]] = [sorted_nodes]
        if window > 0 and len(sorted_nodes) > window:
            batches = [
                sorted_nodes[i : i + window]
                for i in range(0, len(sorted_nodes), window)
            ]
            _log(
                f"[topic_slicer] windowed slice: {len(sorted_nodes)} nodes → "
                f"{len(batches)} batches (≤{window} nodes each)"
            )

        cards_raw: list[dict] = []
        segment_groups: list[dict] = []
        for bi, batch in enumerate(batches):
            batch_cache = cache_path
            if len(batches) > 1:
                batch_cache = cache_path.replace(".json", f"_w{bi}.json")
            batch_label = ""
            if len(batches) > 1:
                idx_start = int(batch[0].get("index", 0))
                idx_end = int(batch[-1].get("index", 0))
                batch_label = (
                    f"【批次 {bi + 1}/{len(batches)}】"
                    f"本次输入仅含节点 {idx_start}–{idx_end}。"
                    f"cards 必须完整覆盖这些节点，不要包含其他节点。"
                )
            batch_cards, batch_groups = await self._fetch_slice_parsed(
                chain,
                batch,
                system,
                cache_path=batch_cache,
                use_cache=use_cache,
                batch_label=batch_label,
            )
            cards_raw.extend(batch_cards)
            segment_groups.extend(batch_groups)
        split_warnings: list[str] = []
        if self.auto_split_oversized and self.max_nodes_per_card > 0:
            cards_raw, segment_groups, split_warnings = _split_oversized_cards(
                cards_raw,
                segment_groups,
                self.max_nodes_per_card,
            )
            for w in split_warnings:
                _log(f"[topic_slicer] {w}")

        if not cards_raw:
            cards_raw = [
                {
                    "title": "未分类",
                    "summary": "切片失败，待人工检查",
                    "category": "未分类",
                    "topic_labels": ["未分类"],
                    "node_start": min(node_indices),
                    "node_end": max(node_indices),
                    "node_order": sorted(node_indices),
                }
            ]

        errors = _validate_cards(cards_raw, node_indices)
        if errors:
            logger.warning("slice validation issues for %s: %s", chain_id, errors)

        from memory_group_store import normalize_group_id

        chain_mg = normalize_group_id(
            str((chain.get("memory_group") or {}).get("id") or chain.get("memory_group_id") or "")
        )
        records = _build_card_records(
            chain_id,
            cards_raw,
            segment_groups,
            self.cards,
            memory_group_id=chain_mg or None,
        )

        result: dict[str, Any] = {
            "chain_id": chain_id,
            "model": self.model,
            "storage_mode": "sliced" if keep > 0 else "full",
            "preserve_recent_turns": keep,
            "context_tail_from_node": context_tail_from_node,
            "tail_turn_count": len(tail_nodes),
            "sliced_turn_count": len(slice_nodes),
            "validation_errors": errors,
            "split_warnings": split_warnings,
            "cards": records,
            "apply": apply,
        }

        if not apply:
            return result

        chain_mg = chain_memory_group_id(chain)
        if chain_mg:
            from memory_group_store import group_is_immutable
            if group_is_immutable(chain_mg):
                raise MemoryImmutableError(chain_mg, item_type="group")

        id_by_key: dict[tuple[str, int], str] = {}
        saved_ids: list[str] = []
        for rec in records:
            rec.pop("node_topics", None)
            cid = self.cards.save(rec)
            saved_ids.append(cid)
            id_by_key[(rec["segment_group"], int(rec["segment_index"]))] = cid

        _link_card_ids(records, id_by_key)
        for rec in records:
            cid = id_by_key[(rec["segment_group"], int(rec["segment_index"]))]
            rec["id"] = cid
            self.cards.save(rec)
            await self._embed_card(cid, rec)

        updated_chain = _apply_node_topics(chain, records)
        imp_meta = dict(updated_chain.get("import_meta") or {})
        imp_meta.update({
            "storage_mode": "sliced" if keep > 0 else imp_meta.get("storage_mode", "full"),
            "preserve_recent_turns": keep or imp_meta.get("preserve_recent_turns"),
            "context_tail_from_node": context_tail_from_node,
            "card_count": len(saved_ids),
        })
        updated_chain["import_meta"] = imp_meta
        self.chains.save(updated_chain)

        all_cards = self.cards.list_all()
        self.labels.rebuild_for_cards(all_cards)

        result["saved_card_ids"] = saved_ids
        return result


async def slice_chain_cli(chain_id: str, apply: bool) -> None:
    slicer = TopicSlicer()
    out = await slicer.slice_chain(chain_id, apply=apply)
    print(json.dumps(out, ensure_ascii=False, indent=2))
