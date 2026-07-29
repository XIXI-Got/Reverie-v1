#!/usr/bin/env python3
# ============================================================
# Memory v3 migration: chains → LLM memory cards + label index.
# Archives v2 topic indexes (coarse bucket titles / pointers).
#
# Usage:
#   python migrate_to_cards_v3.py --chain 5d3fab0b80ad           # dry-run
#   python migrate_to_cards_v3.py --chain 5d3fab0b80ad --apply   # execute
#   python migrate_to_cards_v3.py --all --apply
# ============================================================

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys

from chain_store import ChainStore
from topic_slicer import TopicSlicer, _slice_cache_path
from utils import load_config, now_iso


def _archive_v2_topics(config: dict, apply: bool) -> str | None:
    buckets = config.get("buckets_dir", "buckets")
    topics_dir = os.path.join(buckets, "topics")
    if not os.path.isdir(topics_dir):
        return None
    archive = os.path.join(topics_dir, "_archive_v2")
    if not apply:
        return archive
    os.makedirs(archive, exist_ok=True)
    stamp = now_iso().replace(":", "-")
    for fn in os.listdir(topics_dir):
        if not fn.endswith(".json") or fn.startswith("_"):
            continue
        src = os.path.join(topics_dir, fn)
        dst = os.path.join(archive, f"{stamp}_{fn}")
        shutil.move(src, dst)
    return archive


async def run(
    chain_ids: list[str],
    apply: bool,
    use_cache: bool = False,
    refresh_cache: bool = False,
) -> None:
    config = load_config()
    store = ChainStore(config)
    slicer = TopicSlicer(config)

    if not chain_ids:
        chain_ids = store.list_ids()

    if refresh_cache:
        for cid in chain_ids:
            path = _slice_cache_path(config, cid)
            if os.path.isfile(path):
                os.remove(path)
                print(f"  removed cache: {path}")

    archive_path = _archive_v2_topics(config, apply)
    results = []
    for cid in chain_ids:
        print(f"\n=== slicing chain {cid} (apply={apply}) ===")
        try:
            out = await slicer.slice_chain(cid, apply=apply, use_cache=use_cache)
            results.append(out)
            n_cards = len(out.get("cards") or [])
            errs = out.get("validation_errors") or []
            splits = out.get("split_warnings") or []
            print(f"  cards: {n_cards}, validation_errors: {len(errs)}, auto_splits: {len(splits)}")
            for w in splits:
                print(f"    ! {w}")
            for c in out.get("cards") or []:
                print(
                    f"    [{c.get('segment_index')}/{c.get('segment_total')}] "
                    f"{c.get('title')} nodes {c.get('node_start')}-{c.get('node_end')} "
                    f"cat={c.get('category')} labels={c.get('topic_labels')}"
                )
        except Exception as e:
            print(f"  FAILED: {e}")
            results.append({"chain_id": cid, "error": str(e)})

    summary = {
        "apply": apply,
        "archived_v2_topics_to": archive_path,
        "chains": len(chain_ids),
        "results": results,
    }
    print("\n=== summary ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def _ensure_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def main() -> None:
    _ensure_utf8_console()
    parser = argparse.ArgumentParser(description="Migrate chains to v3 memory cards")
    parser.add_argument("--chain", action="append", dest="chains", help="chain id (repeatable)")
    parser.add_argument("--all", action="store_true", help="all chains")
    parser.add_argument("--apply", action="store_true", help="write cards and archive v2 topics")
    parser.add_argument(
        "--use-cache",
        action="store_true",
        help="reuse buckets/cards/_slice_cache/{chain_id}.json if present",
    )
    parser.add_argument(
        "--refresh-cache",
        action="store_true",
        help="delete slice cache before running (force new LLM call)",
    )
    args = parser.parse_args()

    chain_ids: list[str] = []
    if args.chains:
        chain_ids.extend(args.chains)
    elif args.all:
        chain_ids = ChainStore().list_ids()
    else:
        parser.error("specify --chain ID or --all")

    asyncio.run(run(chain_ids, args.apply, args.use_cache, args.refresh_cache))


if __name__ == "__main__":
    main()
