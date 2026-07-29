#!/usr/bin/env python3
"""
Backfill style_profile for imported memory groups that lack one.

Usage:
  python -X utf8 backfill_persona.py              # all eligible groups
  python -X utf8 backfill_persona.py mg_abc123    # single group
  python -X utf8 backfill_persona.py --dry-run    # list only, no LLM
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from chain_store import ChainStore
from memory_group_store import MemoryGroupStore, is_default_live_group, is_live_chat_group
from persona_analyzer import attach_style_profile_to_group, derive_from_import_enabled
from utils import load_config


def _group_needs_backfill(group: dict) -> bool:
    if is_live_chat_group(group):
        return False
    sp = group.get("style_profile")
    if isinstance(sp, dict) and str(sp.get("tone_anchor") or "").strip():
        return False
    return bool(group.get("chain_ids") or group.get("chain_count"))


def _chain_text_for_group(chain_store: ChainStore, group: dict) -> tuple[str, list[dict]]:
    from import_conversation import merge_turns_into_rounds, parse_deepseek_chat, rounds_to_chain_nodes

    rounds: list[dict] = []
    text_parts: list[str] = []
    for cid in group.get("chain_ids") or []:
        chain = chain_store.get(str(cid))
        if not chain:
            continue
        nodes = chain.get("nodes") or []
        for node in nodes:
            content = str(node.get("content") or "").strip()
            if content:
                text_parts.append(content)
        if nodes and not rounds:
            for node in nodes:
                block = str(node.get("content") or "")
                u, a = "", ""
                for line in block.split("\n"):
                    line = line.strip()
                    if line.startswith("[用户]"):
                        u = line[4:].strip()
                    elif line.startswith("[助手]"):
                        a = line[4:].strip()
                if u or a:
                    rounds.append({"user": u, "assistant": a})
    text = "\n\n".join(text_parts)
    return text, rounds


async def backfill_group(
    config: dict,
    group_id: str,
    *,
    dry_run: bool = False,
) -> bool:
    store = MemoryGroupStore(config)
    group = store.get(group_id)
    if not group:
        print(f"  skip {group_id}: not found")
        return False
    if not _group_needs_backfill(group):
        print(f"  skip {group_id}: already has profile or not import group")
        return False

    if dry_run:
        print(f"  would backfill {group_id} ({group.get('label')})")
        return True

    chain_store = ChainStore(config)
    text, rounds = _chain_text_for_group(chain_store, group)
    profile = await attach_style_profile_to_group(
        config,
        group_id,
        text=text,
        rounds=rounds or None,
        group_store=store,
    )
    if profile:
        print(f"  ok {group_id}: {str(profile.get('tone_anchor', ''))[:60]}…")
        return True
    print(f"  none {group_id}: analysis returned empty (LLM off or failed)")
    return False


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Backfill memory group style profiles")
    parser.add_argument("group_id", nargs="?", help="Optional single group id")
    parser.add_argument("--dry-run", action="store_true", help="List groups only")
    args = parser.parse_args(argv)

    config = load_config()
    if not derive_from_import_enabled(config):
        print("persona.derive_from_import is false — enable in config or pass override")
        return 1

    store = MemoryGroupStore(config)
    if args.group_id:
        targets = [args.group_id]
    else:
        targets = [
            g["id"]
            for g in store.list_all()
            if _group_needs_backfill(g)
        ]

    if not targets:
        print("No groups need backfill.")
        return 0

    print(f"Backfill targets: {len(targets)}")
    ok = 0
    for gid in targets:
        if await backfill_group(config, gid, dry_run=args.dry_run):
            ok += 1
    print(f"Done: {ok}/{len(targets)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
