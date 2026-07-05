# ============================================================
# Module: Batch Importer (import_batch.py)
# Plugin-based directory importer for third-party data exports.
# Detects format ?? maps to Ember's three-layer model.
#
# Supported formats:
#   claude_export  ?? {conversations.json, memories.json, users.json}
#
# Extensible: add a new _DETECTORS entry for future platforms.
# ============================================================

from __future__ import annotations

import json, logging, os, sys, uuid
from dataclasses import dataclass, field
from datetime import datetime
import json, logging, os, sys, uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

_script_dir = os.path.dirname(os.path.abspath(__file__))
_project_dir = os.path.dirname(_script_dir)
for _d in ["core", "stores", "wander"]:
    _p = os.path.join(_project_dir, _d)
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

# Ensure Ember subdirectories are importable regardless of how this module is loaded
_script_dir = os.path.dirname(os.path.abspath(__file__))
_project_dir = os.path.dirname(_script_dir)
for _d in ["core", "stores", "wander"]:
    _p = os.path.join(_project_dir, _d)
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

logger = logging.getLogger("ember.import_batch")

PROFILE_CARD_ID = "profile_claude_export"
PROFILE_GROUP_ID = "mg_import_profile"
PROFILE_GROUP_LABEL = "导入档案"


# ???? Format profile: what a detected export provides ????????????????????

@dataclass
class FormatProfile:
    format_name: str
    source_label: str                       # e.g. "Claude ???????"
    user_data: list[dict]                   # ?? ImpressionMemory
    profile_text: str                       # ?? SummaryCard (single large context profile)
    conversations: list[dict]               # ?? Chain ?? TopicSlicer ?? Card
    convo_message_key: str = "chat_messages"
    convo_sender_field: str = "sender"
    convo_text_field: str = "text"
    convo_title_field: str = "name"
    convo_summary_field: str = "summary"
    sender_map: dict[str, str] = field(default_factory=lambda: {
        "human": "用户", "assistant": "助手",
    })


# ???? Format detectors (pluggable) ??????????????????????????????????????????????????????????

def _detect_claude_export(dir_path: str) -> FormatProfile | None:
    conv_path = os.path.join(dir_path, "conversations.json")
    mem_path = os.path.join(dir_path, "memories.json")
    user_path = os.path.join(dir_path, "users.json")
    if not os.path.exists(conv_path) or not os.path.exists(mem_path):
        return None

    try:
        with open(conv_path, "r", encoding="utf-8-sig") as f:
            convos = json.load(f)
        with open(mem_path, "r", encoding="utf-8-sig") as f:
            memories = json.load(f)
    except (json.JSONDecodeError, Exception):
        return None

    if not isinstance(convos, list) or not isinstance(memories, list):
        return None

    profile_text = ""
    if memories:
        profile_text = str(memories[0].get("conversations_memory", ""))

    users = []
    if os.path.exists(user_path):
        try:
            with open(user_path, "r", encoding="utf-8-sig") as f:
                users = json.load(f)
        except Exception:
            pass

    return FormatProfile(
        format_name="claude_export",
        source_label="Claude ???????",
        user_data=users,
        profile_text=profile_text,
        conversations=convos,
    )


_DETECTORS: list[Callable[[str], FormatProfile | None]] = [
    _detect_claude_export,
]


def detect_format(dir_path: str) -> FormatProfile | None:
    """Auto-detect export format by examining directory contents."""
    for detector in _DETECTORS:
        profile = detector(dir_path)
        if profile:
            return profile
    return None


# ???? Layer mappers: Claude format ?? Ember data model ????????????????????

def map_user_to_impression(user: dict) -> dict:
    return {
        "full_name": str(user.get("full_name", "")),
        "email": str(user.get("email_address", "")),
    }


def map_profile_text_to_card(text: str) -> dict:
    """Map the large context profile blob to a single SummaryCard-like dict."""
    first_line = text.split("\n", 1)[0] if text else ""
    title = first_line.strip("* ").strip()[:80] or "用户画像"
    return {
        "id": PROFILE_CARD_ID,
        "title": title,
        "summary": text[:3000],
        "content": text,
        "category": "个人记忆",
        "keywords": ["用户画像", "导入", "context"],
        "importance": 0.9,
    }


def map_conversation_to_rounds(conv: dict, profile: FormatProfile) -> tuple[str, list[dict]]:
    """Map Claude chat_messages directly to user/assistant dialogue rounds."""
    msgs = conv.get(profile.convo_message_key, [])
    title = str(conv.get(profile.convo_title_field, "") or "").strip()[:80] or "Untitled"

    _sender_to_role = {"human": "user", "assistant": "assistant"}
    merged_turns: list[dict] = []
    for m in msgs:
        sender_raw = str(m.get(profile.convo_sender_field, "unknown"))
        role = _sender_to_role.get(sender_raw)
        if not role:
            continue
        text = str(m.get(profile.convo_text_field, "") or "").strip()
        if not text:
            continue
        turn: dict = {"role": role, "content": text}
        created_at = m.get("created_at")
        if created_at:
            turn["created_at"] = created_at
        if merged_turns and merged_turns[-1]["role"] == role:
            merged_turns[-1]["content"] += "\n" + text
        else:
            merged_turns.append(turn)

    rounds: list[dict] = []
    round_num = 0
    i = 0
    while i < len(merged_turns):
        round_num += 1
        rnd: dict = {"round": round_num, "user": "", "assistant": ""}
        t = merged_turns[i]
        if t["role"] == "user":
            rnd["user"] = t["content"]
            if t.get("created_at"):
                rnd["created_at"] = t["created_at"]
            i += 1
            if i < len(merged_turns) and merged_turns[i]["role"] == "assistant":
                rnd["assistant"] = merged_turns[i]["content"]
                i += 1
        elif t["role"] == "assistant":
            rnd["assistant"] = t["content"]
            if t.get("created_at"):
                rnd["created_at"] = t["created_at"]
            i += 1
        if rnd["user"] or rnd["assistant"]:
            rounds.append(rnd)

    return title, rounds


def map_conversation_to_text(conv: dict, profile: FormatProfile) -> tuple[str, str]:
    """Claude chat_messages ?? [sender] text blocks. Returns (title, body)."""
    msgs = conv.get(profile.convo_message_key, [])
    title = str(conv.get(profile.convo_title_field, "") or "").strip()[:80] or "Untitled"
    sender_map = profile.sender_map

    lines = []
    for m in msgs:
        sender_raw = str(m.get(profile.convo_sender_field, "unknown"))
        sender = sender_map.get(sender_raw, sender_raw)
        text = str(m.get(profile.convo_text_field, "") or "").strip()
        if not text:
            continue
        lines.append(f"[{sender}] {text}")

    return title, "\n\n===EMBER===\n\n".join(lines)


# ???? Batch importer ??????????????????????????????????????????????????????????????????????????????????????

class BatchImporter:
    """Orchestrate full directory import: detect ?? map ?? store."""

    def __init__(self, config: dict, api_base: str = "", *, ember_embedding=None):
        self.config = config
        self.api_base = api_base
        self.ember_embedding = ember_embedding
        self.results: dict[str, Any] = {}

    def _find_group_by_source_ref(self, source_ref: str) -> dict | None:
        ref = (source_ref or "").strip()
        if not ref:
            return None
        from memory_group_store import MemoryGroupStore
        for group in MemoryGroupStore(self.config).list_all():
            if str(group.get("source_ref") or "").strip() == ref:
                return group
        return None

    async def _ensure_profile_archive_group(self) -> dict:
        from memory_group_store import MemoryGroupStore
        from chain_store import ChainStore
        from utils import now_iso

        group_store = MemoryGroupStore(self.config)
        group = group_store.get(PROFILE_GROUP_ID)
        if not group:
            group = group_store.create(
                PROFILE_GROUP_LABEL,
                source_kind="import:profile",
                group_id=PROFILE_GROUP_ID,
            )

        chain_ids = list(group.get("chain_ids") or [])
        if not chain_ids:
            chain_store = ChainStore(self.config)
            group_ref = group_store.chain_group_payload(group)
            chain = {
                "title": PROFILE_GROUP_LABEL,
                "source": "import:profile",
                "created": now_iso(),
                "summary": PROFILE_GROUP_LABEL,
                "nodes": [{
                    "index": 1,
                    "topics": [],
                    "content": "",
                    "source": "import",
                    "source_round": 1,
                }],
                "memory_group": group_ref,
                "memory_group_id": PROFILE_GROUP_ID,
            }
            chain_id = chain_store.save(chain)
            group_store.register_chain(PROFILE_GROUP_ID, chain_id)
            group = group_store.get(PROFILE_GROUP_ID) or group
        return group

    async def import_directory(self, dir_path: str, *, apply_slice: bool = True) -> dict:
        profile = detect_format(dir_path)
        if not profile:
            return {"error": "unrecognized_format", "message": "No compatible export format found in directory"}

        self.results = {"format": profile.format_name, "source": profile.source_label}
        logger.info("Batch import: detected %s from %s", profile.format_name, dir_path)

        # Layer 1: User profile ?? ImpressionMemory
        import_result = await self._import_profile(profile)
        self.results["profile"] = import_result

        # Layer 2: Context profile ?? SummaryCard
        card_result = await self._import_context_card(profile)
        self.results["context_card"] = card_result

        # Layer 3: Conversations ?? Chain ?? TopicSlicer ?? Cards
        convo_results = await self._import_conversations(profile, apply_slice=apply_slice)
        self.results["conversations"] = convo_results

        return self.results

    async def _import_profile(self, profile: FormatProfile) -> dict:
        if not profile.user_data:
            return {"status": "skipped", "reason": "no user data"}
        try:
            from impression_store import ImpressionStore
            store = ImpressionStore(self.config)
            user = profile.user_data[0]
            name = user.get("full_name", user.get("email_address", "unknown"))
            impression = await store.get_impression(name)
            if not impression:
                from ember_types import ImpressionMemory
                impression = ImpressionMemory(
                    user_id=name,
                    occupation=name,
                    communication_style="casual",
                )
            # Update with import data
            info = map_user_to_impression(user)
            if info.get("full_name"):
                impression.occupation = info["full_name"]
            await store.save_impression(impression)
            logger.info("Batch import: saved impression for %s", name)
            return {"status": "ok", "user_id": name}
        except Exception as e:
            logger.warning("Batch import: profile failed: %s", e)
            return {"status": "error", "error": str(e)}

    async def _import_context_card(self, profile: FormatProfile) -> dict:
        if not profile.profile_text.strip():
            return {"status": "skipped", "reason": "no profile text"}
        try:
            from card_store import CardStore
            from chain_store import ChainStore

            group = await self._ensure_profile_archive_group()
            chain_ids = list(group.get("chain_ids") or [])
            chain_id = chain_ids[0] if chain_ids else None

            card_data = map_profile_text_to_card(profile.profile_text)
            card_data["memory_group_id"] = PROFILE_GROUP_ID
            card_data["segment_group"] = PROFILE_GROUP_LABEL
            card_data["segment_index"] = 1
            card_data["segment_total"] = 1
            card_data["node_start"] = 1
            card_data["node_end"] = 1
            if chain_id:
                card_data["chain_id"] = chain_id
                chain_store = ChainStore(self.config)
                chain = chain_store.get(chain_id)
                if chain:
                    nodes = list(chain.get("nodes") or [])
                    if nodes:
                        nodes[0]["content"] = profile.profile_text
                        chain["nodes"] = nodes
                        chain_store.save(chain)

            store = CardStore(self.config)
            saved_id = store.save(card_data)

            if self.ember_embedding:
                try:
                    labels = ", ".join(str(k) for k in (card_data.get("keywords") or []))
                    embed_text = f"{card_data.get('title', '')}\n{card_data.get('summary', '')}\n{labels}"
                    ok = await self.ember_embedding.generate_and_store(saved_id, "card", embed_text)
                    if not ok:
                        logger.warning("Batch import: profile card embedding failed for %s", saved_id)
                except Exception as e:
                    logger.warning("Batch import: profile card embedding failed: %s", e)

            logger.info("Batch import: saved context profile card %s", saved_id)
            return {"status": "ok", "card_id": saved_id, "memory_group_id": PROFILE_GROUP_ID}
        except Exception as e:
            logger.warning("Batch import: context card failed: %s", e)
            return {"status": "error", "error": str(e)}

    async def _import_conversations(self, profile: FormatProfile, *, apply_slice: bool) -> dict:
        results = []
        ok, fail, skip = 0, 0, 0

        for i, conv in enumerate(profile.conversations):
            conv_uuid = str(conv.get("uuid") or "").strip()
            title, rounds = map_conversation_to_rounds(conv, profile)

            if conv_uuid and self._find_group_by_source_ref(conv_uuid):
                skip += 1
                results.append({
                    "index": i,
                    "title": title,
                    "status": "skipped",
                    "reason": "already_imported",
                    "source_ref": conv_uuid,
                })
                continue

            if not rounds or not any(r.get("user") or r.get("assistant") for r in rounds):
                skip += 1
                results.append({"index": i, "title": title, "status": "skipped", "reason": "empty"})
                continue

            if self.api_base:
                ok_count, fail_count = await self._import_via_api(body, title, apply_slice, i, results)
                ok += ok_count
                fail += fail_count
            else:
                local_ok = await self._import_via_pipeline(
                    rounds, title, apply_slice, i, results, source_ref=conv_uuid or None,
                )
                if local_ok:
                    ok += 1
                else:
                    fail += 1

        return {"total": len(profile.conversations), "ok": ok, "failed": fail, "skipped": skip, "items": results}

    async def _import_via_api(self, body: str, title: str, apply_slice: bool, idx: int, results: list) -> tuple[int, int]:
        import urllib.request
        payload = json.dumps({
            "text": body,
            "title": title[:80],
            "memory_group_label": "??????",
            "apply_slice": apply_slice,
        }, ensure_ascii=False).encode("utf-8")

        try:
            req = urllib.request.Request(
                f"{self.api_base}/api/import/conversation",
                data=payload,
                headers={"Content-Type": "application/json; charset=utf-8"},
                method="POST",
            )
            resp = urllib.request.urlopen(req, timeout=120)
            r = json.loads(resp.read())
            mgid = r.get("data", {}).get("memory_group_id", "?")
            status = r.get("data", {}).get("slice_status", "?")
            logger.info("Batch import [%d]: %s ?? group=%s slice=%s", idx, title[:30], mgid, status)
            results.append({"index": idx, "title": title[:40], "status": "ok", "group_id": mgid})
            return 1, 0
        except Exception as e:
            logger.warning("Batch import [%d]: API fail: %s", idx, e)
            results.append({"index": idx, "title": title[:40], "status": "error", "error": str(e)[:100]})
            return 0, 1

    async def _import_via_pipeline(
        self,
        rounds: list[dict],
        title: str,
        apply_slice: bool,
        idx: int,
        results: list,
        *,
        source_ref: str | None = None,
    ) -> bool:
        try:
            from import_conversation import ImportConversationPipeline
            pipeline = ImportConversationPipeline(self.config, ember_embedding=self.ember_embedding)
            r = await pipeline.import_rounds(
                rounds,
                title=title,
                source="import:claude-export",
                apply_slice=apply_slice,
                source_ref=source_ref,
            )
            logger.info("Batch import [%d]: %s ?? %s", idx, title[:30], r.get("memory_group_id", "?"))
            results.append({
                "index": idx,
                "title": title[:40],
                "status": "ok",
                "memory_group_id": r.get("memory_group_id"),
                "source_ref": source_ref,
            })
            return True
        except Exception as e:
            logger.warning("Batch import [%d]: pipeline fail: %s", idx, e)
            results.append({"index": idx, "title": title[:40], "status": "error", "error": str(e)[:100]})
            return False


# ???? Standalone runner?????????????????????????????????????????????????????????????

async def _run_import(dir_path: str) -> None:
    from utils import load_config
    config = load_config()
    importer = BatchImporter(config)
    r = await importer.import_directory(dir_path)
    print(json.dumps(r, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    import asyncio, sys
    path = sys.argv[1] if len(sys.argv) > 1 else "."
    asyncio.run(_run_import(path))
