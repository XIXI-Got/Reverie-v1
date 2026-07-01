# ============================================================
# Module: Topic Index (topic_index.py)
# v2: topic buckets as pointers into dialogue chains (not containers).
# Storage: buckets/topics/{slug}.json
# ============================================================

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from utils import load_config, now_iso

logger = logging.getLogger("reverie.topics")

TOPIC_SCHEMA = "topic-index-v1"

# Built-in topic registry (name → default ref)
DEFAULT_TOPICS: dict[str, str] = {
    "情书事件": "love-letter",
    "编码游戏": "crypto-game",
    "规则讨论": "rule-tweak",
    "系统调整": "memory-tuning",
    "闲聊日常": "casual",
}

_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")


def _chains_surfacing_cfg(config: dict | None = None) -> dict:
    cfg = config or load_config()
    return (cfg.get("chains") or {}).get("surfacing") or {}


def _topic_ref(topic: dict) -> str:
    ref = (topic.get("ref") or "").strip().lower()
    if ref:
        return ref
    return _slugify(topic.get("name") or "")


def _dedupe_keywords(keywords: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for kw in keywords:
        s = (kw or "").strip()
        if len(s) < 2:
            continue
        key = s.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def _shared_topic_label(name: str, label: str) -> bool:
    topic_name = (name or "").strip()
    label_name = (label or "").strip()
    if not topic_name or not label_name:
        return False
    tl = topic_name.lower()
    ll = label_name.lower()
    if tl == ll or tl in ll or ll in tl:
        return True
    topic_tokens = set(_CJK_RUN_RE.findall(topic_name))
    label_tokens = set(_CJK_RUN_RE.findall(label_name))
    return bool(topic_tokens & label_tokens)


def _config_topic_keyword_extras(config: dict | None, ref: str) -> list[str]:
    extras_map = _chains_surfacing_cfg(config).get("topic_keywords") or {}
    if not isinstance(extras_map, dict):
        return []
    ref_key = (ref or "").strip().lower()
    extras = extras_map.get(ref_key) or extras_map.get(ref) or []
    if not isinstance(extras, list):
        return []
    return [str(kw).strip() for kw in extras if str(kw).strip()]


def derive_topic_keywords(
    topic: dict,
    *,
    config: dict | None = None,
    labels: list[dict] | None = None,
) -> list[str]:
    """Build search keywords from topic metadata, labels, and config extras."""
    keywords: list[str] = []
    name = (topic.get("name") or "").strip()
    ref = _topic_ref(topic)

    if name:
        keywords.append(name)
    if ref:
        keywords.append(ref)
        for part in ref.split("-"):
            if len(part) >= 2:
                keywords.append(part)

    for kw in topic.get("keywords") or []:
        s = str(kw).strip()
        if s:
            keywords.append(s)

    for ptr in topic.get("pointers") or []:
        lbl = (ptr.get("label") or "").strip()
        if lbl:
            keywords.append(lbl)

    for lb in labels or []:
        label_name = (lb.get("name") or "").strip()
        if label_name and _shared_topic_label(name, label_name):
            keywords.append(label_name)

    keywords.extend(_config_topic_keyword_extras(config, ref))
    return _dedupe_keywords(keywords)


def _synthetic_topics(config: dict | None = None) -> list[dict]:
    """Fallback topic rows when no on-disk topic index files exist."""
    cfg = config or load_config()
    extras_map = _chains_surfacing_cfg(cfg).get("topic_keywords") or {}
    refs: dict[str, dict] = {}
    for topic_name, ref in DEFAULT_TOPICS.items():
        key = (ref or _slugify(topic_name)).lower()
        refs[key] = {"name": topic_name, "ref": key, "pointers": []}
    if isinstance(extras_map, dict):
        for ref_key in extras_map:
            key = str(ref_key).strip().lower()
            if key and key not in refs:
                refs[key] = {"name": key.replace("-", " "), "ref": key, "pointers": []}
    return list(refs.values())


def build_topic_keyword_map(
    topics: list[dict] | None = None,
    *,
    config: dict | None = None,
    labels: list[dict] | None = None,
) -> dict[str, list[str]]:
    """Map topic ref slug → search keywords (dynamic + config extras)."""
    cfg = config or load_config()
    store = TopicIndexStore(cfg)
    all_topics = topics if topics is not None else store.list_all()
    if not all_topics:
        all_topics = _synthetic_topics(cfg)

    result: dict[str, list[str]] = {}
    for topic in all_topics:
        ref = _topic_ref(topic)
        if not ref:
            continue
        kws = derive_topic_keywords(topic, config=cfg, labels=labels)
        if kws:
            result[ref] = kws
    return result


def _topics_dir(config: dict | None = None) -> str:
    cfg = config or load_config()
    return os.path.join(cfg.get("buckets_dir", "buckets"), "topics")


def _slugify(name: str) -> str:
    s = (name or "").strip().lower()
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"[^\w\u4e00-\u9fff\-]", "", s)
    return s or "topic"


class TopicIndexStore:
    """CRUD for topic index files."""

    def __init__(self, config: dict | None = None):
        self.config = config or load_config()
        self.base = _topics_dir(self.config)
        os.makedirs(self.base, exist_ok=True)

    def _path(self, slug: str) -> str:
        return os.path.join(self.base, f"{_slugify(slug)}.json")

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
                logger.warning(f"topic index load {fn}: {e}")
        return out

    def get(self, slug_or_ref: str) -> dict | None:
        key = (slug_or_ref or "").strip().lower().removeprefix("ref:")
        for t in self.list_all():
            if _slugify(t.get("name", "")) == _slugify(key):
                return t
            if (t.get("ref") or "").lower() == key:
                return t
        path = self._path(key)
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        return None

    def save(self, topic: dict) -> str:
        name = topic.get("name") or "未命名话题"
        slug = _slugify(topic.get("slug") or name)
        topic["schema_version"] = TOPIC_SCHEMA
        topic["name"] = name
        topic["slug"] = slug
        topic["updated"] = now_iso()
        if not topic.get("created"):
            topic["created"] = topic["updated"]
        path = self._path(slug)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(topic, f, ensure_ascii=False, indent=2)
        return slug

    def add_pointer(
        self,
        topic_name: str,
        chain_id: str,
        node_start: int,
        node_end: int,
        *,
        ref: str | None = None,
        label: str | None = None,
    ) -> dict:
        topic = self.get(topic_name) or {
            "name": topic_name,
            "ref": ref or DEFAULT_TOPICS.get(topic_name),
            "pointers": [],
        }
        ptr = {
            "chain_id": chain_id,
            "node_start": int(node_start),
            "node_end": int(node_end),
            "label": label or topic_name,
        }
        pointers: list[dict] = list(topic.get("pointers") or [])
        # merge overlapping same chain
        replaced = False
        for i, p in enumerate(pointers):
            if p.get("chain_id") == chain_id:
                pointers[i] = {
                    "chain_id": chain_id,
                    "node_start": min(int(p["node_start"]), node_start),
                    "node_end": max(int(p["node_end"]), node_end),
                    "label": label or p.get("label") or topic_name,
                }
                replaced = True
                break
        if not replaced:
            pointers.append(ptr)
        topic["pointers"] = pointers
        self.save(topic)
        return topic
