# ============================================================
# Module: Hash-chain integrity audit (M3)
# Append-only .integrity_log.jsonl over normalized memory content.
# ============================================================

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from dataclasses import dataclass, field
from typing import Any, TYPE_CHECKING

from utils import now_iso

if TYPE_CHECKING:
    from card_store import CardStore
    from chain_store import ChainStore
    from memory_group_store import MemoryGroupStore

logger = logging.getLogger("ember.integrity")

LOG_NAME = ".integrity_log.jsonl"
MAX_LOG_BYTES = 5 * 1024 * 1024

# Volatile card JSON keys excluded from content hash.
_CARD_VOLATILE_KEYS = frozenset({
    "updated",
    "score",
})

# Volatile chain JSON keys excluded from node-content hash.
_CHAIN_VOLATILE_KEYS = frozenset({
    "updated",
    "created",
    "schema_version",
})

# "bucket" kept only so historical log entries still count; no live bucket store exists.
_INTEGRITY_ITEM_TYPES = ("bucket", "card", "chain", "group")

_logger_instance: "IntegrityLogger | None" = None
_write_lock = threading.Lock()


@dataclass
class IntegrityReport:
    ok: bool
    broken_chain: bool
    modified: list[dict] = field(default_factory=list)
    missing: list[dict] = field(default_factory=list)
    counts: dict[str, dict[str, int]] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "broken_chain": self.broken_chain,
            "modified": self.modified,
            "missing": self.missing,
            "counts": self.counts,
        }


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _line_hash(entry: dict) -> str:
    line = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
    return _sha256_text(line)


def _rotate_integrity_log_if_needed(log_path: str) -> None:
    try:
        if not os.path.isfile(log_path):
            return
        if os.path.getsize(log_path) < MAX_LOG_BYTES:
            return
        rotated = log_path + ".1"
        if os.path.isfile(rotated):
            os.remove(rotated)
        os.replace(log_path, rotated)
        logger.info("Integrity log rotated (>=%s MB): %s -> %s", MAX_LOG_BYTES // (1024 * 1024), log_path, rotated)
    except OSError as e:
        logger.warning("Integrity log rotation failed: %s", e)


def normalize_card_content(card: dict) -> str:
    """JSON with sort_keys, excluding volatile system fields."""
    payload = {
        k: v for k, v in (card or {}).items()
        if k not in _CARD_VOLATILE_KEYS
    }
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def hash_card(card: dict) -> str:
    return _sha256_text(normalize_card_content(card))


def normalize_chain_content(chain: dict) -> str:
    """Ordered node payloads (excluding chain-level volatile keys)."""
    nodes = chain.get("nodes") or []
    normalized_nodes = []
    for node in sorted(nodes, key=lambda n: int(n.get("index", 0))):
        payload = {
            k: v for k, v in (node or {}).items()
            if k not in _CHAIN_VOLATILE_KEYS
        }
        normalized_nodes.append(payload)
    return json.dumps(
        normalized_nodes,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )


def normalize_group_content(group: dict) -> str:
    """Canonical group fields for integrity hashing."""
    chain_ids = sorted(str(x).strip() for x in (group.get("chain_ids") or []) if str(x).strip())
    payload = {
        "id": group.get("id"),
        "label": group.get("label"),
        "chain_ids": chain_ids,
        "immutable": group.get("immutable"),
    }
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def hash_chain(chain: dict) -> str:
    return _sha256_text(normalize_chain_content(chain))


def hash_group(group: dict) -> str:
    return _sha256_text(normalize_group_content(group))


def _empty_type_counts() -> dict[str, dict[str, int]]:
    return {item_type: {"tracked": 0, "modified": 0, "missing": 0} for item_type in _INTEGRITY_ITEM_TYPES}


def _build_type_counts(
    latest: dict[tuple[str, str], str | None],
    modified: list[dict],
    missing: list[dict],
) -> dict[str, dict[str, int]]:
    counts = _empty_type_counts()
    for (item_type, _item_id), recorded_hash in latest.items():
        if recorded_hash is None or item_type not in counts:
            continue
        counts[item_type]["tracked"] += 1
    for entry in modified:
        item_type = str(entry.get("item_type") or "")
        if item_type in counts:
            counts[item_type]["modified"] += 1
    for entry in missing:
        item_type = str(entry.get("item_type") or "")
        if item_type in counts:
            counts[item_type]["missing"] += 1
    return counts


class IntegrityLogger:
    def __init__(self, config: dict):
        self.buckets_dir = os.path.abspath(config.get("buckets_dir", "buckets"))
        self.log_path = os.path.join(self.buckets_dir, LOG_NAME)
        self._card_store: CardStore | None = None
        self._chain_store: ChainStore | None = None
        self._group_store: MemoryGroupStore | None = None
        self._seq = 0
        self._last_entry_hash = ""
        self._loaded = False

    def bind_stores(
        self,
        card_store: "CardStore | None" = None,
        chain_store: "ChainStore | None" = None,
        group_store: "MemoryGroupStore | None" = None,
    ) -> None:
        self._card_store = card_store
        self._chain_store = chain_store
        self._group_store = group_store

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        self._seq = 0
        self._last_entry_hash = ""
        if not os.path.isfile(self.log_path):
            return
        try:
            with open(self.log_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    entry = json.loads(line)
                    self._seq = int(entry.get("seq", self._seq))
                    self._last_entry_hash = _line_hash(entry)
        except Exception as e:
            logger.warning("Failed to load integrity log tail: %s", e)

    def record_write(
        self,
        item_type: str,
        item_id: str,
        content: str | None,
    ) -> None:
        """Append audit entry. content=None marks deletion."""
        if not item_id:
            return
        with _write_lock:
            self._ensure_loaded()
            self._seq += 1
            entry: dict[str, Any] = {
                "seq": self._seq,
                "ts": now_iso(),
                "item_type": item_type,
                "item_id": item_id,
                "content_sha256": content,
                "prev_entry_sha256": self._last_entry_hash or None,
            }
            line = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
            entry_hash = _line_hash(entry)
            os.makedirs(self.buckets_dir, exist_ok=True)
            _rotate_integrity_log_if_needed(self.log_path)
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                self._last_entry_hash = entry_hash
            except Exception as e:
                logger.warning("Integrity record_write failed for %s/%s: %s", item_type, item_id, e)

    def record_card(self, card: dict) -> None:
        cid = str(card.get("id") or "").strip()
        if not cid:
            return
        self.record_write("card", cid, hash_card(card))

    def record_chain(self, chain: dict) -> None:
        cid = str(chain.get("id") or "").strip()
        if not cid:
            return
        self.record_write("chain", cid, hash_chain(chain))

    def record_group(self, group: dict) -> None:
        gid = str(group.get("id") or "").strip()
        if not gid:
            return
        self.record_write("group", gid, hash_group(group))

    def verify_all(self) -> IntegrityReport:
        if not os.path.isfile(self.log_path):
            return IntegrityReport(ok=True, broken_chain=False, counts=_empty_type_counts())

        try:
            _rotate_integrity_log_if_needed(self.log_path)
        except OSError:
            pass

        entries: list[dict] = []
        try:
            with open(self.log_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        entries.append(json.loads(line))
        except Exception as e:
            logger.warning("Integrity verify: failed reading log: %s", e)
            return IntegrityReport(ok=False, broken_chain=True)

        broken_chain = False
        prev_hash = ""
        for entry in entries:
            expected_prev = prev_hash or None
            if entry.get("prev_entry_sha256") != expected_prev:
                broken_chain = True
                break
            line = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
            prev_hash = _sha256_text(line)

        latest: dict[tuple[str, str], str | None] = {}
        for entry in entries:
            key = (str(entry.get("item_type", "")), str(entry.get("item_id", "")))
            latest[key] = entry.get("content_sha256")

        modified: list[dict] = []
        missing: list[dict] = []

        card_store = self._card_store
        if card_store:
            for cid in card_store.list_ids():
                card = card_store.get(cid)
                if not card:
                    continue
                current = hash_card(card)
                recorded = latest.get(("card", cid))
                if recorded is None:
                    continue
                if recorded != current:
                    modified.append({"item_type": "card", "item_id": cid})

        chain_store = self._chain_store
        if chain_store:
            for cid in chain_store.list_ids():
                chain = chain_store.get(cid)
                if not chain:
                    continue
                current = hash_chain(chain)
                recorded = latest.get(("chain", cid))
                if recorded is None:
                    continue
                if recorded != current:
                    modified.append({"item_type": "chain", "item_id": cid})

        group_store = self._group_store
        if group_store:
            for gid in group_store.list_ids():
                group = group_store.get(gid)
                if not group:
                    continue
                current = hash_group(group)
                recorded = latest.get(("group", gid))
                if recorded is None:
                    continue
                if recorded != current:
                    modified.append({"item_type": "group", "item_id": gid})

        for (item_type, item_id), recorded_hash in latest.items():
            if recorded_hash is None:
                continue
            if item_type == "bucket":
                # Legacy bucket entries: store retired, never report as missing.
                exists = True
            elif item_type == "card":
                exists = bool(card_store and card_store.get(item_id))
            elif item_type == "chain":
                exists = bool(chain_store and chain_store.get(item_id))
            elif item_type == "group":
                exists = bool(group_store and group_store.get(item_id))
            else:
                exists = True
            if not exists:
                missing.append({"item_type": item_type, "item_id": item_id})

        counts = _build_type_counts(latest, modified, missing)
        ok = not broken_chain and not modified and not missing
        return IntegrityReport(
            ok=ok,
            broken_chain=broken_chain,
            modified=modified,
            missing=missing,
            counts=counts,
        )


def init_integrity(config: dict) -> IntegrityLogger:
    global _logger_instance
    _logger_instance = IntegrityLogger(config)
    return _logger_instance


def get_integrity_logger() -> IntegrityLogger | None:
    return _logger_instance


def bind_stores(
    card_store: "CardStore | None" = None,
    chain_store: "ChainStore | None" = None,
    group_store: "MemoryGroupStore | None" = None,
) -> None:
    if _logger_instance:
        _logger_instance.bind_stores(card_store, chain_store, group_store)


def record_write(item_type: str, item_id: str, content: str | None) -> None:
    if _logger_instance:
        _logger_instance.record_write(item_type, item_id, content)


def record_card(card: dict) -> None:
    if _logger_instance:
        _logger_instance.record_card(card)


def record_chain(chain: dict) -> None:
    if _logger_instance:
        _logger_instance.record_chain(chain)


def record_group(group: dict) -> None:
    if _logger_instance:
        _logger_instance.record_group(group)


def verify_all() -> IntegrityReport:
    if not _logger_instance:
        return IntegrityReport(ok=True, broken_chain=False, counts=_empty_type_counts())
    return _logger_instance.verify_all()
