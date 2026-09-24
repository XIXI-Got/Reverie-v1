# ============================================================
# Module: Dialogue Chain Store (chain_store.py)
# v2 memory: temporal narrative chains with ordered nodes.
# Storage: buckets/chains/{chain_id}.json
# ============================================================

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from typing import Any

from utils import load_config, now_iso, MemoryImmutableError, atomic_json_write
from memory_group_store import group_is_immutable, normalize_group_id

logger = logging.getLogger("ember.chains")

CHAIN_SCHEMA = "chain-v1"

ROUND_IN_CONTENT_RE = re.compile(r"第\s*(\d+)\s*轮")


def chain_memory_group_id(chain: dict) -> str:
    mg = chain.get("memory_group") or {}
    return normalize_group_id(str(mg.get("id") or chain.get("memory_group_id") or ""))


def _assert_chain_group_mutable(chain: dict) -> None:
    gid = chain_memory_group_id(chain)
    if gid and group_is_immutable(gid):
        raise MemoryImmutableError(gid, item_type="group")


def _chains_dir(config: dict | None = None) -> str:
    cfg = config or load_config()
    return os.path.join(cfg.get("buckets_dir", "buckets"), "chains")


class ChainStore:
    """CRUD for dialogue chains (JSON files)."""

    def __init__(self, config: dict | None = None):
        self.config = config or load_config()
        self.base = _chains_dir(self.config)
        os.makedirs(self.base, exist_ok=True)

    def _path(self, chain_id: str) -> str:
        safe = re.sub(r"[^\w\-]", "", str(chain_id))
        return os.path.join(self.base, f"{safe}.json")

    def list_ids(self) -> list[str]:
        if not os.path.isdir(self.base):
            return []
        out = []
        for fn in os.listdir(self.base):
            if fn.endswith(".json"):
                out.append(fn[:-5])
        return sorted(out)

    def get(self, chain_id: str) -> dict | None:
        path = self._path(chain_id)
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"chain load failed {chain_id}: {e}")
            return None

    def save(self, chain: dict) -> str:
        _assert_chain_group_mutable(chain)
        cid = chain.get("id") or uuid.uuid4().hex[:12]
        chain["id"] = cid
        chain["schema_version"] = CHAIN_SCHEMA
        chain["updated"] = now_iso()
        if not chain.get("created"):
            chain["created"] = chain["updated"]
        path = self._path(cid)
        atomic_json_write(path, chain)
        try:
            from audit_hooks import after_chain_save
            after_chain_save(dict(chain))
        except Exception:
            pass
        return cid

    def delete(self, chain_id: str) -> bool:
        existing = self.get(chain_id)
        if existing:
            _assert_chain_group_mutable(existing)
        path = self._path(chain_id)
        if os.path.isfile(path):
            os.remove(path)
            try:
                from audit_hooks import after_chain_delete
                after_chain_delete(chain_id)
            except Exception:
                pass
            return True
        return False

    def list_all(self) -> list[dict]:
        return [c for cid in self.list_ids() if (c := self.get(cid))]

    def get_nodes_slice(self, chain_id: str, start: int, end: int) -> list[dict]:
        """1-based inclusive node indices."""
        chain = self.get(chain_id)
        if not chain:
            return []
        nodes = chain.get("nodes") or []
        out = []
        for n in nodes:
            idx = int(n.get("index", 0))
            if start <= idx <= end:
                out.append(n)
        return sorted(out, key=lambda x: int(x.get("index", 0)))

    def format_nodes_list(
        self,
        chain_id: str,
        nodes: list[dict],
        *,
        max_chars: int | None = 2400,
        max_node_chars: int | None = 600,
    ) -> str:
        """Format chain nodes for display or persistence.

        ``max_chars`` / ``max_node_chars`` cap context injection. Pass
        ``None`` (or 0) to keep the full text — live slice cards must.
        """
        chain = self.get(chain_id)
        if not chain or not nodes:
            return ""

        parts: list[str] = []
        title = chain.get("title") or chain_id
        summary = (chain.get("summary") or "").strip()
        header = f"[链 {chain_id}] {title}"
        if summary:
            header += f"\n摘要: {summary}"
        parts.append(header)

        used = len(header)
        unlimited = max_chars is None or int(max_chars) <= 0
        node_cap = None if max_node_chars is None or int(max_node_chars) <= 0 else int(max_node_chars)
        for n in nodes:
            idx = n.get("index", "?")
            topics = ",".join(n.get("topics") or [])
            line = f"节点{idx}"
            if topics:
                line += f"({topics})"
            body = str(n.get("content") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
            if node_cap is not None and len(body) > node_cap:
                body = body[:node_cap] + "…"
            chunk = f"{line}\n{body}" if body else line
            if not unlimited and used + len(chunk) > int(max_chars):
                parts.append(f"…(节点{idx}起省略)")
                break
            parts.append(chunk)
            used += len(chunk) + 2
        return "\n\n".join(parts)

    def format_nodes_text(
        self,
        chain_id: str,
        start: int,
        end: int,
        *,
        max_chars: int = 2400,
    ) -> str:
        nodes = self.get_nodes_slice(chain_id, start, end)
        return self.format_nodes_list(chain_id, nodes, max_chars=max_chars)

    @staticmethod
    def node_sort_key(chain: dict, node: dict) -> tuple:
        """
        Global timeline ordering key across chains.
        Prefers source_round, then min round parsed from content, then chain created + index.
        """
        rnd = node.get("source_round")
        if rnd is not None:
            try:
                return (0, int(rnd), int(node.get("index", 0)), str(chain.get("id", "")))
            except (TypeError, ValueError):
                pass
        content = node.get("content") or ""
        parsed = [int(m.group(1)) for m in ROUND_IN_CONTENT_RE.finditer(content)]
        if parsed:
            return (1, min(parsed), int(node.get("index", 0)), str(chain.get("id", "")))
        created = str(chain.get("created") or "")
        return (2, created, int(node.get("index", 0)), str(chain.get("id", "")))

    def format_timeline_nodes(
        self,
        entries: list[dict],
        *,
        max_chars: int = 3200,
        include_header: bool = True,
    ) -> str:
        """
        Format globally sorted timeline entries.
        Each entry: {chain_id, node, topic_ref?, topic_name?}
        """
        if not entries:
            return ""

        parts: list[str] = []
        if include_header:
            parts.append("【记忆时间线 · 按发生顺序】")

        used = sum(len(p) for p in parts)
        for ent in entries:
            cid = ent.get("chain_id", "")
            n = ent.get("node") or {}
            idx = n.get("index", "?")
            topics = ",".join(n.get("topics") or [])
            ref = ent.get("topic_ref")
            topic_name = ent.get("topic_name")
            label = f"[链{cid}·节点{idx}]"
            if topics:
                label += f"({topics})"
            if ref:
                label += f" ref:{ref}"
            elif topic_name:
                label += f" ·{topic_name}"

            body = (n.get("content") or "").strip()
            if len(body) > 520:
                body = body[:520] + "…"
            chunk = f"{label}\n{body}"
            if used + len(chunk) > max_chars:
                parts.append(f"…(节点{idx}起省略，共{len(entries)}个节点)")
                break
            parts.append(chunk)
            used += len(chunk)
        return "\n\n".join(parts)
