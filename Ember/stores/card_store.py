# ============================================================
# Module: Memory Card Store (card_store.py)
# v3: LLM-sliced semantic memory cards + label index.
# Storage: buckets/cards/{id}.json, buckets/labels/{slug}.json
# ============================================================

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import uuid
from typing import Any

from chain_store import ChainStore, chain_memory_group_id
from memory_group_store import group_is_immutable, normalize_group_id
from utils import cleanup_stale_file_locks, cross_process_file_lock, load_config, now_iso, MemoryImmutableError

logger = logging.getLogger("ember.cards")

_write_lock = threading.Lock()

CARD_SCHEMA = "memory-card-v1"
LABEL_SCHEMA = "label-index-v1"

VALID_CATEGORIES = frozenset({"个人记忆", "工作记忆", "技术记忆", "未分类"})

# Legacy aliases → canonical (read/write normalize)
CATEGORY_ALIASES = {
    "技术知识": "技术记忆",
    "观点讨论": "工作记忆",
    "technical": "技术记忆",
    "opinion": "工作记忆",
    "personal": "个人记忆",
    "project": "工作记忆",
    "work": "工作记忆",
}


def normalize_category(cat: str | None) -> str:
    raw = (cat or "").strip() or "未分类"
    mapped = CATEGORY_ALIASES.get(raw, raw)
    return mapped if mapped in VALID_CATEGORIES else "未分类"


def clean_topic_labels(labels: list | None) -> list[str]:
    """Drop empty / category-duplicating labels (avoids 未分类 tag + category tab)."""
    out: list[str] = []
    seen: set[str] = set()
    skip = set(VALID_CATEGORIES) | set(CATEGORY_ALIASES.keys())
    for x in labels or []:
        s = str(x).strip()
        if not s or s in skip or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out



def _cards_dir(config: dict | None = None) -> str:
    cfg = config or load_config()
    return os.path.join(cfg.get("buckets_dir", "buckets"), "cards")


def _labels_dir(config: dict | None = None) -> str:
    cfg = config or load_config()
    return os.path.join(cfg.get("buckets_dir", "buckets"), "labels")


def slugify_label(name: str) -> str:
    s = (name or "").strip().lower()
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"[^\w\u4e00-\u9fff\-]", "", s)
    return s or "label"


class CardStore:
    """CRUD for memory cards."""

    def __init__(self, config: dict | None = None):
        self.config = config or load_config()
        self.base = _cards_dir(self.config)
        os.makedirs(self.base, exist_ok=True)
        try:
            cleanup_stale_file_locks(self.base)
        except Exception as e:
            logger.debug("stale lock cleanup skipped: %s", e)
        self.chains = ChainStore(self.config)

    def _path(self, card_id: str) -> str:
        safe = re.sub(r"[^\w\-]", "", str(card_id))
        return os.path.join(self.base, f"{safe}.json")

    def list_ids(self) -> list[str]:
        if not os.path.isdir(self.base):
            return []
        return sorted(fn[:-5] for fn in os.listdir(self.base) if fn.endswith(".json"))

    def get(self, card_id: str) -> dict | None:
        path = self._path(card_id)
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"card load failed {card_id}: {e}")
            return None

    def list_all(self) -> list[dict]:
        return [c for cid in self.list_ids() if (c := self.get(cid))]

    def _resolve_group_id(self, card: dict) -> str:
        gid = normalize_group_id(str(card.get("memory_group_id") or ""))
        if gid:
            return gid
        chain_id = str(card.get("chain_id") or "")
        if chain_id:
            chain = self.chains.get(chain_id)
            if chain:
                return chain_memory_group_id(chain)
        return ""

    def _assert_group_mutable(self, card: dict) -> None:
        gid = self._resolve_group_id(card)
        if gid and group_is_immutable(gid):
            raise MemoryImmutableError(gid, item_type="group")

    def save(self, card: dict, *, touch: bool = True) -> str:
        """Persist a card.

        ``touch=False`` keeps the existing ``updated`` stamp — for derived-field
        writes (e.g. decay ``score``) that are not content updates.
        """
        cid = card.get("id") or uuid.uuid4().hex[:12]
        existing = self.get(cid)
        if existing and existing.get("immutable"):
            raise MemoryImmutableError(str(cid), item_type="card")
        self._assert_group_mutable(card)
        if existing:
            self._assert_group_mutable(existing)
        card["id"] = cid
        card["schema_version"] = CARD_SCHEMA
        if touch or not card.get("updated"):
            card["updated"] = now_iso()
        if not card.get("created"):
            card["created"] = card["updated"]
        cat = str(card.get("category") or "未分类").strip()
        card["category"] = normalize_category(cat)
        path = self._path(cid)
        with _write_lock:
            with cross_process_file_lock(path):
                fd, tmp = tempfile.mkstemp(dir=self.base, suffix=".json.tmp")
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        json.dump(card, f, ensure_ascii=False, indent=2)
                    os.replace(tmp, path)
                except Exception:
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                    raise
        try:
            from audit_hooks import after_card_save
            after_card_save(dict(card))
        except Exception:
            pass
        return cid

    def delete(self, card_id: str) -> bool:
        path = self._path(card_id)
        existing = self.get(card_id)
        if existing and existing.get("immutable"):
            raise MemoryImmutableError(str(card_id), item_type="card")
        if existing:
            self._assert_group_mutable(existing)
        with _write_lock:
            with cross_process_file_lock(path):
                if os.path.isfile(path):
                    os.remove(path)
                    try:
                        from audit_hooks import after_card_delete
                        after_card_delete(card_id)
                    except Exception:
                        pass
                    return True
        return False

    def build_excerpt(
        self,
        chain_id: str,
        node_order: list[int],
        *,
        max_chars: int | None = 3200,
    ) -> str:
        """Cut dialogue text from chain nodes in order.

        Preserves in-node newlines and separates turns with blank lines.
        Prefixes a speaker label when ``source``/``role`` is known and the
        body does not already start with one.
        """
        chain = self.chains.get(chain_id)
        if not chain or not node_order:
            return ""
        index_map = {int(n.get("index", 0)): n for n in (chain.get("nodes") or [])}
        role_map = {
            "user": "用户",
            "human": "用户",
            "assistant": "助手",
            "ai": "助手",
            "system": "系统",
        }
        speaker_re = re.compile(r"^\[(用户|助手|系统|User|Assistant|System)\]", re.I)
        parts: list[str] = []
        used = 0
        unlimited = max_chars is None or int(max_chars) <= 0
        cap = 0 if unlimited else int(max_chars)
        for idx in node_order:
            n = index_map.get(int(idx))
            if not n:
                continue
            body = str(n.get("content") or "")
            body = body.replace("\r\n", "\n").replace("\r", "\n").strip()
            if not body:
                continue
            source = str(n.get("source") or n.get("role") or "").strip().lower()
            label = role_map.get(source)
            if label and not speaker_re.match(body):
                body = f"[{label}]\n{body}"
            if not unlimited and used + len(body) > cap:
                remain = cap - used
                if remain > 80:
                    parts.append(body[:remain] + "…")
                break
            parts.append(body)
            used += len(body) + 2
        return "\n\n".join(parts)

    def cards_in_group(self, segment_group: str) -> list[dict]:
        if not segment_group:
            return []
        cards = [c for c in self.list_all() if c.get("segment_group") == segment_group]
        cards.sort(key=lambda c: int(c.get("segment_index") or 0))
        return cards

    def list_segments(self, *, memory_group_id: str | None = None) -> list[dict]:
        """Group v3 cards into imported memory segments (segment_group)."""
        from memory_group_store import normalize_group_id

        filter_gid = normalize_group_id(memory_group_id) if memory_group_id else ""
        groups: dict[str, list[dict]] = {}
        for card in self.list_all():
            if filter_gid:
                card_gid = normalize_group_id(str(card.get("memory_group_id") or ""))
                if not card_gid and card.get("chain_id"):
                    chain = self.chains.get(str(card.get("chain_id")))
                    if chain:
                        card_gid = normalize_group_id(
                            str((chain.get("memory_group") or {}).get("id")
                                or chain.get("memory_group_id") or "")
                        )
                if card_gid != filter_gid:
                    continue
            sg = str(card.get("segment_group") or "").strip()
            if not sg:
                continue
            groups.setdefault(sg, []).append(card)

        out: list[dict] = []
        for sg, cards in groups.items():
            cards.sort(key=lambda c: int(c.get("segment_index") or 0))
            first = cards[0]
            labels: list[str] = []
            seen_labels: set[str] = set()
            for c in cards:
                for lb in c.get("topic_labels") or []:
                    s = str(lb).strip()
                    if s and s not in seen_labels:
                        seen_labels.add(s)
                        labels.append(s)
            titles = [str(c.get("title") or "").strip() for c in cards if c.get("title")]
            title = titles[0] if titles else (
                sg.split(":")[-1] if ":" in sg else "记忆段"
            )
            summaries = [str(c.get("summary") or "").strip() for c in cards if c.get("summary")]
            if len(summaries) == 1:
                summary = summaries[0]
            elif len(titles) > 1:
                summary = f"共 {len(cards)} 节 · {titles[0]} … {titles[-1]}"
            else:
                summary = summaries[0] if summaries else ""
            mg_id = str(first.get("memory_group_id") or "").strip()
            if not mg_id and first.get("chain_id"):
                chain = self.chains.get(str(first.get("chain_id")))
                if chain:
                    mg_id = str(
                        (chain.get("memory_group") or {}).get("id")
                        or chain.get("memory_group_id") or ""
                    ).strip()
            out.append({
                "id": sg,
                "segment_group": sg,
                "title": title,
                "summary": summary,
                "card_count": len(cards),
                "segment_total": int(first.get("segment_total") or len(cards)),
                "chain_id": first.get("chain_id"),
                "memory_group_id": mg_id or None,
                "timeline_order": min(int(c.get("timeline_order") or 0) for c in cards),
                "topic_labels": labels[:8],
                "card_titles": titles,
                "cards": [
                    {
                        "id": c.get("id"),
                        "title": c.get("title") or "",
                        "category": c.get("category") or "未分类",
                    }
                    for c in cards
                ],
            })
        covered_chains = {str(s.get("chain_id") or "") for s in out if s.get("chain_id")}
        for chain in self.chains.list_all():
            cid = str(chain.get("id") or "")
            if not cid or cid.startswith("live_"):
                continue
            if cid in covered_chains:
                continue
            chain_gid = normalize_group_id(
                str((chain.get("memory_group") or {}).get("id")
                    or chain.get("memory_group_id") or "")
            )
            if filter_gid and chain_gid != filter_gid:
                continue
            imp = chain.get("import_meta") or {}
            if str(imp.get("storage_mode") or "") != "full":
                continue
            nodes = chain.get("nodes") or []
            if not nodes:
                continue
            sg = f"{cid}:full"
            first_content = str((nodes[0].get("content") or "")).strip().replace("\n", " ")[:160]
            out.append({
                "id": sg,
                "segment_group": sg,
                "title": chain.get("title") or cid,
                "summary": (chain.get("summary") or first_content or "")[:240],
                "card_count": 0,
                "segment_total": 1,
                "chain_id": cid,
                "memory_group_id": chain_gid or None,
                "timeline_order": 0,
                "topic_labels": [],
                "card_titles": [],
                "is_full_chain": True,
                "cards": [],
            })
        out.sort(
            key=lambda x: (
                x.get("timeline_order") is None,
                x.get("timeline_order") if x.get("timeline_order") is not None else 0,
                x.get("title") or "",
            )
        )
        return out

    def resolve_segments_to_card_ids(self, segment_groups: list[str]) -> list[str]:
        """Expand segment groups to ordered card ids (deduped, segment order preserved)."""
        ids: list[str] = []
        seen: set[str] = set()
        for sg in segment_groups:
            sg_s = str(sg).strip()
            if not sg_s:
                continue
            for card in self.cards_in_group(sg_s):
                cid = str(card.get("id") or "").strip()
                if cid and cid not in seen:
                    seen.add(cid)
                    ids.append(cid)
        return ids

    def adjacent_cards(self, card_id: str) -> tuple[dict | None, dict | None]:
        card = self.get(card_id)
        if not card:
            return None, None
        prev_id = card.get("prev_card_id")
        next_id = card.get("next_card_id")
        return (
            self.get(prev_id) if prev_id else None,
            self.get(next_id) if next_id else None,
        )


class LabelIndexStore:
    """Semantic topic label → card id list (not a second copy of content)."""

    def __init__(self, config: dict | None = None):
        self.config = config or load_config()
        self.base = _labels_dir(self.config)
        os.makedirs(self.base, exist_ok=True)

    def _path(self, slug: str) -> str:
        return os.path.join(self.base, f"{slugify_label(slug)}.json")

    def list_all(self) -> list[dict]:
        out = []
        if not os.path.isdir(self.base):
            return out
        for fn in os.listdir(self.base):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(self.base, fn), "r", encoding="utf-8") as f:
                    out.append(json.load(f))
            except Exception as e:
                logger.warning(f"label index load {fn}: {e}")
        return out

    def get(self, name_or_slug: str) -> dict | None:
        key = slugify_label(name_or_slug)
        for lb in self.list_all():
            if slugify_label(lb.get("name", "")) == key:
                return lb
        path = self._path(key)
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        return None

    def rebuild_for_cards(self, cards: list[dict]) -> None:
        """Rebuild all label index files from card topic_labels."""
        if not os.path.isdir(self.base):
            os.makedirs(self.base, exist_ok=True)
        for fn in os.listdir(self.base):
            if fn.endswith(".json") and not fn.startswith("_"):
                try:
                    os.remove(os.path.join(self.base, fn))
                except OSError:
                    pass

        buckets: dict[str, list[str]] = {}
        for card in cards:
            cid = card.get("id")
            if not cid:
                continue
            for label in card.get("topic_labels") or []:
                name = str(label).strip()
                if name:
                    buckets.setdefault(name, []).append(cid)

        for name, ids in buckets.items():
            self._write_label(name, ids)

    def _write_label(self, name: str, card_ids: list[str]) -> None:
        slug = slugify_label(name)
        data = {
            "name": name,
            "slug": slug,
            "schema_version": LABEL_SCHEMA,
            "card_ids": list(dict.fromkeys(card_ids)),
            "updated": now_iso(),
        }
        with open(self._path(slug), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
