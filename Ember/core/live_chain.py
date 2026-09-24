# ============================================================
# Module: Live chain (live_chain.py)
# Append chat turns to a per-conversation dialogue chain (session ledger).
# ============================================================

from __future__ import annotations

import logging
import re
import uuid
from typing import Any

from chain_store import ChainStore, chain_memory_group_id
from utils import load_config, now_iso

logger = logging.getLogger("reverie.live_chain")

LIVE_CHAIN_PREFIX = "live_"


def _surf_cfg(config: dict) -> dict:
    return config.get("surfacing", {}) or {}


def _chains_cfg(config: dict) -> dict:
    return config.get("chains", {}) or {}


def live_chain_enabled(config: dict) -> bool:
    return bool(_surf_cfg(config).get("live_chain_enabled", True))


def chain_id_for_conv(conv_id: str) -> str:
    safe = re.sub(r"[^\w\-]", "", str(conv_id))
    return f"{LIVE_CHAIN_PREFIX}{safe}"


class LiveChainStore:
    """Per-conversation append-only chain for real-time session memory."""

    def __init__(self, config: dict | None = None):
        self.config = config or load_config()
        self.store = ChainStore(self.config)

    def ensure_chain(
        self,
        conv_id: str,
        *,
        title: str = "",
        memory_group_id: str | None = None,
        project_id: str = "",
    ) -> str:
        cid = chain_id_for_conv(conv_id)
        chain = self.store.get(cid)
        from utils import normalize_project_id

        norm_pid = normalize_project_id(project_id)
        if chain:
            if norm_pid and not (chain.get("project_id") or "").strip():
                chain["project_id"] = norm_pid
                try:
                    self.store.save(chain)
                except Exception:
                    logger.debug("live_chain project_id stamp failed %s", cid)
            return cid
        chain = {
            "id": cid,
            "title": title or f"会话链·{conv_id[:8]}",
            "source": "live_chat",
            "conv_id": conv_id,
            "created": now_iso(),
            "summary": "",
            "nodes": [],
            "project_id": norm_pid,
        }
        from memory_group_store import (
            DEFAULT_LIVE_GROUP_ID,
            MemoryGroupStore,
            ensure_default_live_group,
            normalize_group_id,
        )

        groups = MemoryGroupStore(self.config)
        gid = str(memory_group_id or "").strip()
        if not gid:
            gid = DEFAULT_LIVE_GROUP_ID
        if gid == DEFAULT_LIVE_GROUP_ID:
            group_doc = ensure_default_live_group(groups)
        else:
            norm_gid = normalize_group_id(gid)
            group_doc = groups.get(norm_gid) if norm_gid else None
            if group_doc:
                gid = norm_gid
        if group_doc:
            chain["memory_group_id"] = group_doc["id"]
            chain["memory_group"] = groups.chain_group_payload(group_doc)
        self.store.save(chain)
        if chain.get("memory_group_id"):
            groups.register_chain(str(chain["memory_group_id"]), cid)
        return cid

    def append_turn(
        self,
        conv_id: str,
        user_content: str,
        assistant_content: str,
        *,
        user_msg_id: str | None = None,
        assistant_msg_id: str | None = None,
    ) -> int:
        cid = self.ensure_chain(conv_id)
        chain = self.store.get(cid) or {}
        nodes = list(chain.get("nodes") or [])
        idx = len(nodes) + 1
        u = (user_content or "").strip()
        a = (assistant_content or "").strip()
        if not u and not a:
            return idx - 1 if idx > 1 else 0
        block = ""
        if u:
            block += f"[用户] {u}"
        if a:
            if block:
                block += "\n\n"
            block += f"[助手] {a}"
        node: dict[str, Any] = {
            "index": idx,
            "topics": [],
            "content": block,
            "source": "live_chat",
            "importance": 4,
            "valence": 0.5,
            "arousal": 0.4,
        }
        if user_msg_id:
            node["user_msg_id"] = user_msg_id
        if assistant_msg_id:
            node["assistant_msg_id"] = assistant_msg_id
        nodes.append(node)
        chain["nodes"] = nodes
        chain["updated"] = now_iso()
        self.store.save(chain)
        self._maybe_compact(cid)
        return idx

    def _maybe_compact(self, chain_id: str) -> int:
        """Merge older single-turn nodes into packed segments."""
        cfg = _surf_cfg(self.config)
        pack_turns = max(2, int(cfg.get("live_chain_pack_turns", 4)))
        pack_chars = max(500, int(cfg.get("live_chain_pack_min_chars", 2400)))
        keep_recent = max(1, int(cfg.get("live_chain_keep_recent_turns", 2)))

        chain = self.store.get(chain_id)
        if not chain:
            return 0
        nodes = list(chain.get("nodes") or [])
        packed = 0

        while True:
            singles = [n for n in nodes if n.get("source") == "live_chat" and not n.get("frozen")]
            if len(singles) <= keep_recent:
                break
            packable = singles[: len(singles) - keep_recent]
            if not packable:
                break
            total_packable_chars = sum(
                len(str(n.get("content") or "")) for n in packable
            )
            if len(packable) < pack_turns and total_packable_chars < pack_chars:
                break
            n_pack = pack_turns if len(packable) >= pack_turns else len(packable)
            batch = packable[:n_pack]

            merged_parts = [str(n.get("content") or "").strip() for n in batch]
            merged = "\n\n---\n\n".join(p for p in merged_parts if p)
            first_idx = int(batch[0].get("index") or 0)
            last_idx = int(batch[-1].get("index") or first_idx)
            pack_node: dict[str, Any] = {
                "index": first_idx,
                "topics": [],
                "content": merged,
                "source": "live_pack",
                "importance": 4,
                "valence": 0.5,
                "arousal": 0.4,
                "packed_from": [int(n.get("index") or 0) for n in batch],
                "turn_count": len(batch),
            }

            batch_indices = {int(n.get("index") or 0) for n in batch}
            new_nodes: list[dict] = []
            inserted = False
            for n in nodes:
                if int(n.get("index") or 0) in batch_indices:
                    if not inserted:
                        new_nodes.append(pack_node)
                        inserted = True
                    continue
                new_nodes.append(n)
            for i, n in enumerate(new_nodes, 1):
                n["index"] = i
            nodes = new_nodes
            packed += 1

        if packed:
            chain["nodes"] = nodes
            chain["updated"] = now_iso()
            self.store.save(chain)
            logger.info("live_chain compacted chain=%s packs=%d nodes=%d", chain_id, packed, len(nodes))
        return packed

    def tail_nodes(self, conv_id: str, n: int | None = None) -> list[dict]:
        cid = chain_id_for_conv(conv_id)
        chain = self.store.get(cid)
        if not chain:
            return []
        nodes = chain.get("nodes") or []
        count = max(1, int(n or _surf_cfg(self.config).get("live_chain_tail_nodes", 4)))
        return nodes[-count:]

    def pack_tail_hit(
        self,
        conv_id: str,
        *,
        n: int | None = None,
        narrative_resume: bool = False,
    ) -> dict[str, Any] | None:
        cid = chain_id_for_conv(conv_id)
        chain = self.store.get(cid)
        nodes = self.tail_nodes(conv_id, n)
        if not nodes:
            return None

        start = int(nodes[0].get("index") or 1)
        end = int(nodes[-1].get("index") or start)
        body = self.store.format_nodes_list(cid, nodes, max_chars=2800 if narrative_resume else 2200)
        if not body:
            return None

        mode = "live_resume" if narrative_resume else "live_tail"
        session_title = (chain.get("title") or "当前会话").strip()
        content = f"（{session_title}）\n{body}"

        return {
            "id": f"live:{cid}:{end}",
            "name": "当前会话",
            "about": "当前会话",
            "content": content,
            "preview": f"会话节点{start}-{end}",
            "retrieval_score": 0.95,
            "chain_id": cid,
            "anchor_node": end,
            "node_range": f"{start}-{end}",
            "node_count": len(nodes),
            "surface_mode": mode,
            "extraction_sort": "narrative",
            "layer": 2 if narrative_resume else 1,
            "live_chain": True,
            "project_id": (chain.get("project_id") or ""),
            "memory_group_id": chain_memory_group_id(chain) if chain else "",
        }

    def delete_chain(self, conv_id: str) -> bool:
        return self.store.delete(chain_id_for_conv(conv_id))
