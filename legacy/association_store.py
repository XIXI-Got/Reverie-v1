# ============================================================
# Module: Dynamic Association Store (association_store.py)
# 模块：动态关联词表存储
#
# Stores keyword→expansion mappings in a JSON file, separate
# from config.yaml.  Merged with static config associations at
# query time.  Supports runtime add/remove via API.
# 将关键词→扩展词的映射存储在独立 JSON 文件中（与 config.yaml
# 分离）。检索时与 config 静态关联词合并。支持通过 API 运行时增删。
# ============================================================

from __future__ import annotations

import json
import os
import threading
from typing import Dict, List

ASSOCIATIONS_FILENAME = ".associations.json"

_lock = threading.Lock()


def _store_path(buckets_dir: str) -> str:
    return os.path.join(buckets_dir, ASSOCIATIONS_FILENAME)


def load(buckets_dir: str) -> Dict[str, List[str]]:
    """Load dynamic associations from JSON file."""
    path = _store_path(buckets_dir)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: Dict[str, List[str]] = {}
    for key, val in data.items():
        if isinstance(val, list):
            out[str(key)] = [str(v) for v in val if str(v).strip()]
    return out


def save(buckets_dir: str, data: Dict[str, List[str]]) -> None:
    """Persist dynamic associations to JSON file."""
    path = _store_path(buckets_dir)
    os.makedirs(buckets_dir, exist_ok=True)
    clean: Dict[str, List[str]] = {}
    for key, val in data.items():
        clean[str(key)] = [str(v) for v in val if str(v).strip()]
    with _lock:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)


def add(buckets_dir: str, keyword: str, expansions: List[str]) -> Dict[str, List[str]]:
    """Add or update a keyword's expansion list. Returns full store."""
    kw = str(keyword).strip()
    if not kw:
        return load(buckets_dir)
    data = load(buckets_dir)
    existing = data.get(kw, [])
    for e in expansions:
        e_str = str(e).strip()
        if e_str and e_str not in existing:
            existing.append(e_str)
    data[kw] = existing
    save(buckets_dir, data)
    return data


def remove(buckets_dir: str, keyword: str) -> Dict[str, List[str]]:
    """Remove a keyword entirely. Returns full store."""
    kw = str(keyword).strip()
    data = load(buckets_dir)
    data.pop(kw, None)
    save(buckets_dir, data)
    return data


def remove_expansion(buckets_dir: str, keyword: str, expansion: str) -> Dict[str, List[str]]:
    """Remove a single expansion from a keyword. Keeps keyword if list non-empty."""
    kw = str(keyword).strip()
    ex = str(expansion).strip()
    data = load(buckets_dir)
    if kw in data and ex in data[kw]:
        data[kw].remove(ex)
        if not data[kw]:
            del data[kw]
    save(buckets_dir, data)
    return data


def merged(buckets_dir: str, config: dict) -> Dict[str, List[str]]:
    """Return static (config) + dynamic (JSON) associations merged.
    Dynamic entries for the same keyword append to static list."""
    mm = config.get("memory_match", {}) or {}
    static: dict = mm.get("associations") or {}
    if not isinstance(static, dict):
        static = {}
    dynamic = load(buckets_dir)
    out: Dict[str, List[str]] = {}
    all_keys = set(static.keys()) | set(dynamic.keys())
    for key in all_keys:
        merged_list: List[str] = []
        seen: set = set()
        for v in static.get(key, []):
            v_str = str(v).strip()
            if v_str and v_str not in seen:
                seen.add(v_str)
                merged_list.append(v_str)
        for v in dynamic.get(key, []):
            v_str = str(v).strip()
            if v_str and v_str not in seen:
                seen.add(v_str)
                merged_list.append(v_str)
        if merged_list:
            out[key] = merged_list
    return out
