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

import frontmatter

from utils import now_iso

if TYPE_CHECKING:
    from bucket_manager import BucketManager
    from card_store import CardStore

logger = logging.getLogger("ember.integrity")

LOG_NAME = ".integrity_log.jsonl"

# Volatile bucket frontmatter keys excluded from content hash (decay/touch noise).
_BUCKET_VOLATILE_KEYS = frozenset({
    "last_active",
    "activation_count",
    "last_active_tick",
})

# Volatile card JSON keys excluded from content hash.
_CARD_VOLATILE_KEYS = frozenset({
    "updated",
    "score",
})

_logger_instance: "IntegrityLogger | None" = None
_write_lock = threading.Lock()


@dataclass
class IntegrityReport:
    ok: bool
    broken_chain: bool
    modified: list[dict] = field(default_factory=list)
    missing: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "broken_chain": self.broken_chain,
            "modified": self.modified,
            "missing": self.missing,
        }


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _line_hash(entry: dict) -> str:
    line = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
    return _sha256_text(line)


def normalize_bucket_content(metadata: dict, body: str) -> str:
    """Sorted frontmatter (minus volatile keys) + body."""
    meta = dict(metadata or {})
    for key in _BUCKET_VOLATILE_KEYS:
        meta.pop(key, None)
    lines = ["---"]
    for key in sorted(meta.keys()):
        val = meta[key]
        if isinstance(val, (dict, list)):
            dumped = json.dumps(val, ensure_ascii=False, sort_keys=True)
            lines.append(f"{key}: {dumped}")
        else:
            lines.append(f"{key}: {val}")
    lines.append("---")
    lines.append(body or "")
    return "\n".join(lines)


def normalize_card_content(card: dict) -> str:
    """JSON with sort_keys, excluding volatile system fields."""
    payload = {
        k: v for k, v in (card or {}).items()
        if k not in _CARD_VOLATILE_KEYS
    }
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def hash_bucket(metadata: dict, body: str) -> str:
    return _sha256_text(normalize_bucket_content(metadata, body))


def hash_card(card: dict) -> str:
    return _sha256_text(normalize_card_content(card))


class IntegrityLogger:
    def __init__(self, config: dict):
        self.buckets_dir = os.path.abspath(config.get("buckets_dir", "buckets"))
        self.log_path = os.path.join(self.buckets_dir, LOG_NAME)
        self._bucket_mgr: BucketManager | None = None
        self._card_store: CardStore | None = None
        self._seq = 0
        self._last_entry_hash = ""
        self._loaded = False

    def bind_stores(
        self,
        bucket_mgr: "BucketManager | None" = None,
        card_store: "CardStore | None" = None,
    ) -> None:
        self._bucket_mgr = bucket_mgr
        self._card_store = card_store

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
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                self._last_entry_hash = entry_hash
            except Exception as e:
                logger.warning("Integrity record_write failed for %s/%s: %s", item_type, item_id, e)

    def record_bucket_file(self, file_path: str) -> None:
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                post = frontmatter.loads(f.read())
            meta = dict(post.metadata)
            digest = hash_bucket(meta, post.content or "")
            item_id = str(meta.get("id") or os.path.basename(file_path))
            self.record_write("bucket", item_id, digest)
        except Exception as e:
            logger.warning("Integrity record_bucket_file failed %s: %s", file_path, e)

    def record_bucket_id(self, bucket_mgr: "BucketManager", bucket_id: str) -> None:
        file_path = bucket_mgr._find_bucket_file(bucket_id)
        if file_path:
            self.record_bucket_file(file_path)

    def record_card(self, card: dict) -> None:
        cid = str(card.get("id") or "").strip()
        if not cid:
            return
        self.record_write("card", cid, hash_card(card))

    def verify_all(self) -> IntegrityReport:
        entries: list[dict] = []
        if os.path.isfile(self.log_path):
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

        bucket_mgr = self._bucket_mgr
        if bucket_mgr:
            for file_path in bucket_mgr._iter_bucket_file_paths(include_archive=True):
                bucket = bucket_mgr._load_bucket(file_path)
                if not bucket:
                    continue
                bid = bucket["id"]
                current = hash_bucket(bucket.get("metadata") or {}, bucket.get("content") or "")
                recorded = latest.get(("bucket", bid))
                if recorded is None:
                    continue
                if recorded != current:
                    modified.append({"item_type": "bucket", "item_id": bid})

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

        for (item_type, item_id), recorded_hash in latest.items():
            if recorded_hash is None:
                continue
            if item_type == "bucket":
                exists = bool(bucket_mgr and bucket_mgr._find_bucket_file(item_id))
            elif item_type == "card":
                exists = bool(card_store and card_store.get(item_id))
            else:
                exists = True
            if not exists:
                missing.append({"item_type": item_type, "item_id": item_id})

        ok = not broken_chain and not modified and not missing
        return IntegrityReport(
            ok=ok,
            broken_chain=broken_chain,
            modified=modified,
            missing=missing,
        )


def init_integrity(config: dict) -> IntegrityLogger:
    global _logger_instance
    _logger_instance = IntegrityLogger(config)
    return _logger_instance


def get_integrity_logger() -> IntegrityLogger | None:
    return _logger_instance


def bind_stores(
    bucket_mgr: "BucketManager | None" = None,
    card_store: "CardStore | None" = None,
) -> None:
    if _logger_instance:
        _logger_instance.bind_stores(bucket_mgr, card_store)


def record_write(item_type: str, item_id: str, content: str | None) -> None:
    if _logger_instance:
        _logger_instance.record_write(item_type, item_id, content)


def record_bucket_id(bucket_mgr: "BucketManager", bucket_id: str) -> None:
    if _logger_instance:
        _logger_instance.record_bucket_id(bucket_mgr, bucket_id)


def record_card(card: dict) -> None:
    if _logger_instance:
        _logger_instance.record_card(card)


def verify_all() -> IntegrityReport:
    if not _logger_instance:
        return IntegrityReport(ok=True, broken_chain=False)
    return _logger_instance.verify_all()
