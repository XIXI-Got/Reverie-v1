# Backfill topic slices for imported chains stuck in pending/failed.
# Usage:
#   python tools/backfill_slices.py            # slice all pending/failed import chains
#   python tools/backfill_slices.py --dry-run  # list only
#   python tools/backfill_slices.py --group mg_xxx   # limit to one memory group
#   python tools/backfill_slices.py --status pending failed  # which states to retry
from __future__ import annotations

import argparse
import asyncio
import io
import os
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in ("core", "stores", "wander", "."):
    p = os.path.join(_root, _d)
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

from utils import load_config
from chain_store import ChainStore
from import_conversation import ImportConversationPipeline, find_backfill_slice_targets


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default=None)
    ap.add_argument("--status", nargs="+", default=["pending", "failed"])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    config = load_config()
    ember_embedding = None
    try:
        from ember_embedding import EmberEmbeddingStore
        ember_embedding = EmberEmbeddingStore(config)
    except Exception as e:
        print(f"[warn] embedding store unavailable, cards will lack vectors: {e}")

    chains = ChainStore(config)
    targets = find_backfill_slice_targets(chains, set(args.status), args.group)
    print(f"targets: {len(targets)}")
    for cid, title, n, st in targets:
        print(f"  {cid}  [{st}]  nodes={n}  {title}")
    if args.dry_run or not targets:
        return

    pipeline = ImportConversationPipeline(config, ember_embedding=ember_embedding)
    ok = fail = 0
    for i, (cid, title, n, _st) in enumerate(targets, 1):
        t0 = time.time()
        print(f"[{i}/{len(targets)}] slicing {cid} ({n} nodes) {title} ...", flush=True)
        try:
            r = await pipeline.run_slice_now(cid)
            status = r.get("slice_status")
            print(f"    -> {status} cards={r.get('card_count', 0)} "
                  f"({time.time() - t0:.0f}s)")
            ok += status == "done"
            fail += status != "done"
            if r.get("validation_errors"):
                print(f"    validation: {r['validation_errors'][:3]}")
        except Exception as e:
            fail += 1
            print(f"    -> EXCEPTION {e}")
    print(f"done: ok={ok} fail={fail}")


if __name__ == "__main__":
    asyncio.run(main())
