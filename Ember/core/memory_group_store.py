# ============================================================
# Module: Memory group store (memory_group_store.py)
# Provenance partition for imported memory chains (one import batch / source).
# ============================================================

from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from typing import Any

from utils import load_config, now_iso, MemoryImmutableError, atomic_json_write

logger = logging.getLogger("reverie.memory_groups")

GROUP_SCHEMA = "memory-group-v1"
DEFAULT_LIVE_GROUP_ID = "mg_reverie_live"
DEFAULT_LIVE_GROUP_LABEL = "本地对话组"


def is_default_live_group(group_id: str) -> bool:
    return normalize_group_id(group_id) == DEFAULT_LIVE_GROUP_ID


def is_live_chat_group(group: dict | None) -> bool:
    if not group:
        return False
    if is_default_live_group(str(group.get("id") or "")):
        return True
    return str(group.get("source_kind") or "").strip() == "live_chat"


def ensure_default_live_group(store: "MemoryGroupStore | None" = None) -> dict:
    """Shared memory group for in-app chat conversations without an explicit import."""
    store = store or MemoryGroupStore()
    existing = store.get(DEFAULT_LIVE_GROUP_ID)
    if existing:
        if (existing.get("label") or "").strip() != DEFAULT_LIVE_GROUP_LABEL:
            existing["label"] = DEFAULT_LIVE_GROUP_LABEL
            store.save(existing)
        return existing
    return store.create(
        DEFAULT_LIVE_GROUP_LABEL,
        source_kind="live_chat",
        group_id=DEFAULT_LIVE_GROUP_ID,
    )


def _groups_dir(config: dict | None = None) -> str:
    cfg = config or load_config()
    return os.path.join(cfg.get("buckets_dir", "buckets"), "groups")


def normalize_group_id(group_id: str) -> str:
    raw = str(group_id or "").strip()
    if not raw:
        return ""
    if raw.startswith("mg_"):
        return re.sub(r"[^\w\-]", "", raw)
    safe = re.sub(r"[^\w\-]", "", raw)
    return f"mg_{safe}" if safe else ""


_GROUP_IMMUTABLE_CACHE: dict[str, tuple[bool, float]] = {}
_GROUP_IMMUTABLE_CACHE_TTL = 5.0


def invalidate_group_immutable_cache(group_id: str | None = None) -> None:
    if group_id:
        _GROUP_IMMUTABLE_CACHE.pop(normalize_group_id(group_id), None)
    else:
        _GROUP_IMMUTABLE_CACHE.clear()


def group_is_immutable(
    group_id: str,
    store: "MemoryGroupStore | None" = None,
) -> bool:
    gid = normalize_group_id(group_id)
    if not gid:
        return False
    now = time.monotonic()
    cached = _GROUP_IMMUTABLE_CACHE.get(gid)
    if cached is not None and now - cached[1] < _GROUP_IMMUTABLE_CACHE_TTL:
        return cached[0]
    store = store or MemoryGroupStore()
    group = store.get(gid)
    locked = bool(group and group.get("immutable"))
    _GROUP_IMMUTABLE_CACHE[gid] = (locked, now)
    return locked


def _normalize_collection(value: str | None) -> str:
    """Empty string means uncategorized (no separate entity)."""
    return str(value or "").strip()


def _group_core_snapshot(group: dict) -> tuple:
    # collection is organizational metadata; we treat it like label for immutable
    # groups — both are in the core snapshot, so locked groups reject changes to either.
    return (
        str(group.get("label") or ""),
        _normalize_collection(group.get("collection")),
        str(group.get("source_kind") or "") or None,
        str(group.get("source_ref") or "") or None,
        str(group.get("source_hash") or "") or None,
        tuple(str(x).strip() for x in (group.get("chain_ids") or []) if str(x).strip()),
        json.dumps(group.get("style_profile"), sort_keys=True, default=str)
        if group.get("style_profile") is not None
        else None,
        bool(group.get("immutable")),
    )


class MemoryGroupStore:
    """CRUD for memory group index files under buckets/groups/."""

    def __init__(self, config: dict | None = None):
        self.config = config or load_config()
        self.base = _groups_dir(self.config)
        os.makedirs(self.base, exist_ok=True)

    def _path(self, group_id: str) -> str:
        gid = normalize_group_id(group_id)
        return os.path.join(self.base, f"{gid}.json")

    def list_ids(self) -> list[str]:
        if not os.path.isdir(self.base):
            return []
        return sorted(
            fn[:-5] for fn in os.listdir(self.base) if fn.endswith(".json")
        )

    def get(self, group_id: str) -> dict | None:
        path = self._path(group_id)
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning("memory group load failed %s: %s", group_id, e)
            return None

    def list_all(self) -> list[dict]:
        return [g for gid in self.list_ids() if (g := self.get(gid))]

    def create(
        self,
        label: str,
        *,
        source_kind: str | None = None,
        source_ref: str | None = None,
        source_hash: str | None = None,
        group_id: str | None = None,
        collection: str | None = None,
    ) -> dict:
        gid = normalize_group_id(group_id) if group_id else f"mg_{uuid.uuid4().hex[:12]}"
        now = now_iso()
        doc: dict[str, Any] = {
            "id": gid,
            "schema_version": GROUP_SCHEMA,
            "label": (label or "").strip() or gid,
            "collection": _normalize_collection(collection),
            "source_kind": (source_kind or "").strip() or None,
            "source_ref": (source_ref or "").strip() or None,
            "source_hash": (source_hash or "").strip() or None,
            "chain_ids": [],
            "chain_count": 0,
            "style_profile": None,
            "created": now,
            "updated": now,
        }
        self.save(doc)
        return doc

    def set_collection(self, group_id: str, collection: str | None) -> dict | None:
        """Update collection tag only (organizational metadata)."""
        gid = normalize_group_id(group_id)
        if not gid:
            return None
        group = self.get(gid)
        if not group:
            return None
        group["collection"] = _normalize_collection(collection)
        self.save(group)
        return group

    def save(self, group: dict) -> str:
        gid = normalize_group_id(str(group.get("id") or ""))
        if not gid:
            raise ValueError("memory group id required")
        existing = self.get(gid)
        if existing and existing.get("immutable"):
            if group.get("immutable") is False:
                group = {**existing, "immutable": False}
            elif _group_core_snapshot(existing) != _group_core_snapshot({**existing, **group, "id": gid}):
                raise MemoryImmutableError(gid, item_type="group")
        group["id"] = gid
        group["schema_version"] = GROUP_SCHEMA
        if "collection" in group:
            group["collection"] = _normalize_collection(group.get("collection"))
        group["updated"] = now_iso()
        if not group.get("created"):
            group["created"] = group["updated"]
        chain_ids = [
            str(x).strip()
            for x in (group.get("chain_ids") or [])
            if str(x).strip()
        ]
        group["chain_ids"] = list(dict.fromkeys(chain_ids))
        group["chain_count"] = len(group["chain_ids"])
        atomic_json_write(self._path(gid), group)
        invalidate_group_immutable_cache(gid)
        try:
            from audit_hooks import after_group_save
            after_group_save(dict(group))
        except Exception:
            pass
        return gid

    def register_chain(self, group_id: str, chain_id: str) -> dict | None:
        gid = normalize_group_id(group_id)
        cid = str(chain_id or "").strip()
        if not gid or not cid:
            return None
        if group_is_immutable(gid, self):
            raise MemoryImmutableError(gid, item_type="group")
        group = self.get(gid)
        if not group:
            return None
        ids = list(group.get("chain_ids") or [])
        if cid not in ids:
            ids.append(cid)
        group["chain_ids"] = ids
        self.save(group)
        return group

    def unregister_chain(self, group_id: str, chain_id: str) -> dict | None:
        gid = normalize_group_id(group_id)
        cid = str(chain_id or "").strip()
        if not gid or not cid:
            return None
        if group_is_immutable(gid, self):
            raise MemoryImmutableError(gid, item_type="group")
        group = self.get(gid)
        if not group:
            return None
        ids = [x for x in (group.get("chain_ids") or []) if str(x).strip() != cid]
        group["chain_ids"] = ids
        self.save(group)
        return group

    def set_style_profile(self, group_id: str, profile: dict | None) -> dict | None:
        """Attach or clear style_profile on a memory group."""
        gid = normalize_group_id(group_id)
        if not gid:
            return None
        if group_is_immutable(gid, self):
            raise MemoryImmutableError(gid, item_type="group")
        group = self.get(gid)
        if not group:
            return None
        if profile is None:
            group["style_profile"] = None
        elif isinstance(profile, dict):
            tone = str(profile.get("tone_anchor") or "").strip()
            calibration = profile.get("calibration")
            has_calibration = isinstance(calibration, dict) and bool(calibration)
            # A group with no effective anchor yet may still hold a pending
            # calibration report; group_tone_anchor() falls back to the config
            # default while tone_anchor stays empty.
            if not tone and not has_calibration:
                return group
            cleaned: dict[str, Any] = {
                "tone_anchor": tone[:500],
                "traits": profile.get("traits") if isinstance(profile.get("traits"), dict) else {},
                "analyzed_at": profile.get("analyzed_at") or now_iso(),
                "sample_size": max(0, int(profile.get("sample_size") or 0)),
            }
            # #18: pass through structured constraints + calibration report
            constraints = profile.get("constraints")
            if isinstance(constraints, dict):
                cleaned["constraints"] = constraints
            if has_calibration:
                cleaned["calibration"] = calibration
            if profile.get("manual"):
                cleaned["manual"] = True
            group["style_profile"] = cleaned
        else:
            return group
        self.save(group)
        return group

    def chain_group_payload(self, group: dict) -> dict[str, Any]:
        """Compact group reference stored on chains and returned by APIs."""
        payload: dict[str, Any] = {
            "id": group.get("id"),
            "label": group.get("label") or group.get("id"),
            "source_kind": group.get("source_kind"),
            "source_ref": group.get("source_ref"),
            "imported_at": group.get("created"),
        }
        sp = group.get("style_profile")
        if isinstance(sp, dict) and str(sp.get("tone_anchor") or "").strip():
            payload["style_profile"] = sp
        return payload
