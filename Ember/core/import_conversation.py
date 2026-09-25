# ============================================================
# Module: Import conversation pipeline (import_conversation.py)
# Parse imported chat → chain-v1 → optional topic slice (tail kept raw).
# Does NOT auto-create seed conversations (user starts manually).
# ============================================================

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from chain_store import ChainStore
from memory_group_store import MemoryGroupStore, normalize_group_id, group_is_immutable
from topic_slicer import TopicSlicer
from utils import load_config, now_iso, MemoryImmutableError

logger = logging.getLogger("ember.import_conversation")


def find_backfill_slice_targets(
    chains: ChainStore,
    statuses: set[str] | list[str],
    group_id: str | None = None,
) -> list[tuple[str, str, int, str]]:
    """Import chains whose slice_status is in *statuses* (pending/failed backfill)."""
    status_set = set(statuses)
    out: list[tuple[str, str, int, str]] = []
    for ch in chains.list_all():
        cid = str(ch.get("id") or "")
        if not cid or cid.startswith("live_"):
            continue
        if not str(ch.get("source") or "").startswith("import"):
            continue
        if group_id and str(ch.get("memory_group_id") or "") != group_id:
            continue
        meta = ch.get("import_meta") or {}
        st = str(meta.get("slice_status") or "")
        if st in status_set:
            out.append((
                cid,
                str(ch.get("title") or "")[:40],
                len(ch.get("nodes") or []),
                st,
            ))
    return out


def _import_cfg(config: dict) -> dict:
    return config.get("import", {}) or {}


_ROLE_ALIASES = {
    "用户": "user", "human": "user", "user": "user", "我": "user",
    "助手": "assistant", "ai": "assistant", "assistant": "assistant",
}


def parse_deepseek_chat(text: str) -> list[dict]:
    """Parse DeepSeek chat export style with toleration for damaged Chinese. Fixed for batch import."""
    turns: list[dict] = []
    rounds = re.split(r"\n===.+\n", text or "")
    if len(rounds) < 2:
        rounds = re.split(r"\n---+\n", text or "")
    round_num = 0

    for block in rounds:
        block = block.strip()
        if not block:
            continue
        round_num += 1
        # Skip CSV-like metadata lines (only if the block has no role markers at all)
        first_line = block.split("\n", 1)[0].strip()
        if ("," in first_line or "，" in first_line) and not re.match(r"^\[(.+?)\]", first_line):
            continue
        lines = block.split("\n")
        current_role: str | None = None
        current_lines: list[str] = []
        for line in lines:
            role_match = re.match(r"^\[(.+?)\]\s*(.*)", line)
            if role_match:
                if current_lines and current_role:
                    content = "\n".join(current_lines).strip()
                    if content:
                        turns.append({"role": current_role, "content": content, "round": round_num})
                raw_role = role_match.group(1).strip()
                lookup_key = raw_role.lower() if raw_role.isascii() else raw_role
                role = _ROLE_ALIASES.get(lookup_key)
                if role:
                    current_role = role
                    rest = role_match.group(2).strip()
                    current_lines = [rest] if rest else []
                else:
                    current_role = None
            elif current_role:
                current_lines.append(line)
        if current_lines and current_role:
            content = "\n".join(current_lines).strip()
            if content:
                turns.append({"role": current_role, "content": content, "round": round_num})

    # Merge consecutive same-role blocks (user-user or assistant-assistant)
    merged: list[dict] = []
    for turn in turns:
        if merged and merged[-1]["role"] == turn["role"]:
            merged[-1]["content"] += "\n" + turn["content"]
        else:
            merged.append(turn)
    return merged

def merge_turns_into_rounds(turns: list[dict]) -> list[dict]:
    """Merge user/assistant turns sharing the same round into one exchange."""
    by_round: dict[int, dict[str, str]] = {}
    order: list[int] = []
    for t in turns:
        rnd = int(t.get("round") or 0)
        if rnd not in by_round:
            by_round[rnd] = {}
            order.append(rnd)
        role = str(t.get("role") or "")
        content = str(t.get("content") or "").strip()
        if content:
            by_round[rnd][role] = (
                (by_round[rnd].get(role, "") + "\n" + content).strip()
                if by_round[rnd].get(role)
                else content
            )
    out: list[dict] = []
    for rnd in sorted(order):
        block = by_round[rnd]
        out.append({
            "round": rnd,
            "user": block.get("user", ""),
                   "assistant": block.get("assistant", ""),
        })
    return out


def rounds_to_chain_nodes(rounds: list[dict]) -> list[dict]:
    """One chain node per dialogue round (user + assistant), live-chain style."""
    nodes: list[dict] = []
    for i, rnd in enumerate(rounds, start=1):
        u = str(rnd.get("user") or "").strip()
        a = str(rnd.get("assistant") or "").strip()
        if not u and not a:
            continue
        block = ""
        if u:
            block += f"[用户] {u}"
        if a:
            if block:
                block += "\n\n"
            block += f"[助手] {a}"
        nodes.append({
            "index": i,
            "topics": [],
            "content": block,
            "source": "import",
            "source_round": int(rnd.get("round") or i),
        })
    return nodes


def _build_summary(nodes: list[dict], max_len: int = 400) -> str:
    bits: list[str] = []
    for n in nodes[:8]:
        t = (n.get("content") or "").strip().replace("\n", " ")[:80]
        if t:
            bits.append(t)
    s = " → ".join(bits)
    return (s[:max_len] + "…") if len(s) > max_len else s


class ImportConversationPipeline:
    """Import raw chat text into a memory chain (+ optional card slicing)."""

    def __init__(self, config: dict | None = None, *, ember_embedding=None):
        self.config = config or load_config()
        self.chains = ChainStore(self.config)
        self.groups = MemoryGroupStore(self.config)
        self.slicer = TopicSlicer(self.config, ember_embedding=ember_embedding)
        self.ember_embedding = ember_embedding
        imp = _import_cfg(self.config)
        self.keep_recent_turns = max(1, int(imp.get("keep_recent_turns", 5)))
        self.slice_if_turns_gt = max(
            self.keep_recent_turns,
            int(imp.get("slice_if_turns_gt", self.keep_recent_turns)),
        )

    async def _maybe_attach_style_profile(
        self,
        group_id: str,
        *,
        text: str,
        rounds: list[dict],
    ) -> None:
        from utils import persona_enabled

        if not persona_enabled(self.config):
            return
        try:
            from persona_analyzer import attach_style_profile_to_group

            await attach_style_profile_to_group(
                self.config,
                group_id,
                text=text,
                rounds=rounds,
                group_store=self.groups,
            )
        except Exception as e:
            logger.debug("style profile derivation skipped: %s", e)

    def parse_text(self, text: str) -> list[dict]:
        turns = parse_deepseek_chat(text)
        return merge_turns_into_rounds(turns)

    async def import_rounds(
        self,
        rounds: list[dict],
        *,
        title: str | None = None,
        source: str = "import:deepseek-txt",
        apply_slice: bool = True,
        use_slice_cache: bool = False,
        memory_group_label: str | None = None,
        memory_group_id: str | None = None,
        source_ref: str | None = None,
        text: str | None = None,
        collection: str | None = None,
    ) -> dict[str, Any]:
        """
        Save pre-parsed dialogue rounds → chain → optional topic slice.

        Tail ``keep_recent_turns`` nodes stay full text on the chain (not card-sliced).
        Never creates a chat conversation.
        """
        nodes = rounds_to_chain_nodes(rounds)
        if not nodes:
            raise ValueError("no dialogue rounds parsed from import")

        turn_count = len(nodes)
        needs_slice = turn_count > self.slice_if_turns_gt
        storage_mode = "slice_pending" if needs_slice else "full"

        chain_title = (title or "").strip() or f"导入对话·{turn_count}轮"
        group_label = (memory_group_label or "").strip() or chain_title
        existing_gid = normalize_group_id(memory_group_id) if memory_group_id else ""
        if existing_gid:
            from memory_group_store import is_default_live_group

            if is_default_live_group(existing_gid):
                raise ValueError("「应用内对话」组仅用于实时聊天，请选择其他组或新建组导入")
            group_doc = self.groups.get(existing_gid)
            if not group_doc:
                group_doc = self.groups.create(
                    group_label,
                    source_kind=source,
                    source_ref=source_ref,
                    group_id=existing_gid,
                    collection=collection,
                )
            elif (group_doc.get("chain_ids") or group_doc.get("chain_count", 0)):
                raise ValueError(
                    "该记忆组已有导入对话，每组仅允许一条记忆链"
                )
        else:
            group_doc = self.groups.create(
                group_label,
                source_kind=source,
                source_ref=source_ref,
                collection=collection,
            )
        group_ref = self.groups.chain_group_payload(group_doc)

        chain: dict[str, Any] = {
            "title": chain_title,
            "source": source,
            "created": now_iso(),
            "summary": _build_summary(nodes),
            "nodes": nodes,
            "memory_group": group_ref,
            "memory_group_id": group_ref["id"],
            "import_meta": {
                "storage_mode": storage_mode,
                "turn_count": turn_count,
                "keep_recent_turns": self.keep_recent_turns,
                "slice_if_turns_gt": self.slice_if_turns_gt,
                "slice_status": "pending" if needs_slice else "skipped",
            },
        }
        if needs_slice:
            tail_from = max(1, turn_count - self.keep_recent_turns + 1)
            chain["import_meta"]["context_tail_from_node"] = tail_from

        chain_id = self.chains.save(chain)
        self.groups.register_chain(group_ref["id"], chain_id)

        style_text = text
        if not style_text:
            style_text = "\n\n".join(
                f"[用户] {r.get('user', '')}\n\n[助手] {r.get('assistant', '')}".strip()
                for r in rounds
                if r.get("user") or r.get("assistant")
            )
        await self._maybe_attach_style_profile(
            group_ref["id"],
            text=style_text,
            rounds=rounds,
        )
        group_doc = self.groups.get(group_ref["id"]) or group_doc
        group_ref = self.groups.chain_group_payload(group_doc)

        result: dict[str, Any] = {
            "chain_id": chain_id,
            "memory_group": group_ref,
            "memory_group_id": group_ref["id"],
            "title": chain_title,
            "turn_count": turn_count,
            "storage_mode": storage_mode,
            "needs_slice": needs_slice,
            "keep_recent_turns": self.keep_recent_turns,
            "cards": [],
            "saved_card_ids": [],
            "validation_errors": [],
        }

        sp = group_doc.get("style_profile")
        if isinstance(sp, dict):
            result["style_profile"] = sp

        if not needs_slice:
            result["slice_status"] = "skipped"
            return result

        if not apply_slice:
            result["slice_skipped"] = True
            result["slice_status"] = "skipped"
            return result

        result["slice_status"] = "pending"
        from bg_tasks import track_background_task

        track_background_task(
            asyncio.create_task(
                self._run_slice_job(
                    chain_id,
                    use_slice_cache=use_slice_cache,
                )
            )
        )
        return result

    async def import_text(
        self,
        text: str,
        *,
        title: str | None = None,
        source: str = "import:deepseek-txt",
        apply_slice: bool = True,
        use_slice_cache: bool = False,
        memory_group_label: str | None = None,
        memory_group_id: str | None = None,
        source_ref: str | None = None,
        collection: str | None = None,
    ) -> dict[str, Any]:
        """Parse chat text then delegate to :meth:`import_rounds`."""
        rounds = self.parse_text(text)
        return await self.import_rounds(
            rounds,
            title=title,
            source=source,
            apply_slice=apply_slice,
            use_slice_cache=use_slice_cache,
            memory_group_label=memory_group_label,
            memory_group_id=memory_group_id,
            source_ref=source_ref,
            text=text,
            collection=collection,
        )

    async def _run_slice_job(
        self,
        chain_id: str,
        *,
        use_slice_cache: bool = False,
    ) -> dict[str, Any]:
        """Background topic slice (LLM may take 1–3 minutes). Updates chain import_meta."""
        chain = self.chains.get(chain_id)
        if not chain:
            return {"chain_id": chain_id, "slice_status": "failed", "slice_error": "chain not found"}

        imp_meta = dict(chain.get("import_meta") or {})
        imp_meta["slice_status"] = "running"
        imp_meta.pop("slice_error", None)
        chain["import_meta"] = imp_meta
        self.chains.save(chain)

        try:
            slice_out = await self.slicer.slice_chain(
                chain_id,
                apply=True,
                use_cache=use_slice_cache,
                preserve_recent_turns=self.keep_recent_turns,
            )
        except Exception as e:
            logger.exception("import slice failed chain=%s", chain_id)
            updated = self.chains.get(chain_id) or {}
            imp = dict(updated.get("import_meta") or {})
            imp["slice_status"] = "failed"
            imp["slice_error"] = str(e)
            imp["storage_mode"] = "slice_pending"
            updated["import_meta"] = imp
            self.chains.save(updated)
            return {
                "chain_id": chain_id,
                "slice_status": "failed",
                "slice_error": str(e),
            }

        saved_ids = slice_out.get("saved_card_ids") or []
        updated = self.chains.get(chain_id) or {}
        imp = dict(updated.get("import_meta") or {})
        imp["slice_status"] = "done"
        imp["storage_mode"] = "sliced"
        imp["card_count"] = len(saved_ids)
        if slice_out.get("context_tail_from_node"):
            imp["context_tail_from_node"] = slice_out["context_tail_from_node"]
        imp.pop("slice_error", None)
        updated["import_meta"] = imp
        self.chains.save(updated)
        logger.info(
            "import slice done chain=%s cards=%d",
            chain_id,
            len(saved_ids),
        )
        return {
            "chain_id": chain_id,
            "slice_status": "done",
            "saved_card_ids": saved_ids,
            "card_count": len(saved_ids),
            "validation_errors": slice_out.get("validation_errors") or [],
        }

    async def run_slice_now(
        self,
        chain_id: str,
        *,
        use_slice_cache: bool = False,
    ) -> dict[str, Any]:
        """Await slice completion (for retry API or tests)."""
        return await self._run_slice_job(chain_id, use_slice_cache=use_slice_cache)

    async def clear_group_import(self, group_id: str) -> dict[str, Any]:
        """Remove imported chain(s) and sliced cards for a memory group (allows re-import)."""
        from card_store import CardStore

        gid = normalize_group_id(group_id)
        if not gid:
            raise ValueError("memory group id required")
        group = self.groups.get(gid)
        if not group:
            raise ValueError("memory group not found")
        if group_is_immutable(gid, self.groups):
            raise MemoryImmutableError(gid, item_type="group")

        chain_ids = list(dict.fromkeys(
            str(x).strip()
            for x in (group.get("chain_ids") or [])
            if str(x).strip()
        ))
        if not chain_ids:
            for chain in self.chains.list_all():
                cid = str(chain.get("id") or "")
                if not cid or cid.startswith("live_"):
                    continue
                mg = chain.get("memory_group") or {}
                chain_gid = normalize_group_id(
                    str(mg.get("id") or chain.get("memory_group_id") or "")
                )
                if chain_gid == gid:
                    chain_ids.append(cid)
            chain_ids = list(dict.fromkeys(chain_ids))

        card_store = CardStore(self.config)
        deleted_card_ids: list[str] = []
        deleted_chain_ids: list[str] = []

        for cid in chain_ids:
            for card in card_store.list_all():
                if str(card.get("chain_id") or "") != cid:
                    continue
                card_id = str(card.get("id") or "").strip()
                if card_id and card_store.delete(card_id):
                    deleted_card_ids.append(card_id)
                    if self.ember_embedding:
                        try:
                            await self.ember_embedding.delete(card_id, "card")
                        except Exception as e:
                            logger.warning("card embedding delete failed for %s: %s", card_id, e)
            if self.chains.delete(cid):
                deleted_chain_ids.append(cid)
            self.groups.unregister_chain(gid, cid)

        group = self.groups.get(gid) or group
        group["chain_ids"] = []
        self.groups.save(group)

        return {
            "memory_group_id": gid,
            "deleted_chain_ids": deleted_chain_ids,
            "deleted_card_ids": deleted_card_ids,
            "deleted_card_count": len(deleted_card_ids),
        }
