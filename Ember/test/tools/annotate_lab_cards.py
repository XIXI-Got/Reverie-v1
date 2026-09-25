#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Re-annotate lab cards with the official live-card title/summary rules.

Uses core/live_card_annotate._ANNOTATE_SYSTEM (same 专有值/数字/实体+事件 rules
as stores/docs/topic_slicing_rules.md). Local sentence-splice is only fallback.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.dirname(TOOLS_DIR)
ROOT = os.path.dirname(TEST_DIR)
sys.path.insert(0, TEST_DIR)
from _paths import OUTPUT_DIR  # noqa: E402

for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
sys.path.insert(0, ROOT)

from lab_store import default_lab_dir, ensure_lab_dir  # noqa: E402


def _setup_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
            return
        except Exception:
            pass
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


def _bind_lab() -> str:
    lab = default_lab_dir()
    ensure_lab_dir(lab)
    os.environ["REVERIE_BUCKETS_DIR"] = lab
    os.environ["EMBER_LAB_STORE"] = "1"
    return lab


async def annotate_lab(*, concurrency: int = 4) -> dict:
    from utils import load_config
    from card_store import CardStore
    from live_card_annotate import ST_DONE, annotate_card, _fill_local_fallback

    _bind_lab()
    cfg = load_config()
    store = CardStore(cfg)
    cards = sorted(store.list_all(), key=lambda c: int(c.get("segment_index") or 0))
    if not cards:
        print("[annotate-lab] no cards", flush=True)
        return {"n": 0}

    for c in cards:
        c["annotate_status"] = "pending"
        c["annotate_attempts"] = 0
        c.pop("annotate_error", None)
        store.save(c)

    sem = asyncio.Semaphore(max(1, concurrency))
    ok = 0
    fail = 0

    async def _one(card: dict) -> None:
        nonlocal ok, fail
        cid = card["id"]
        async with sem:
            try:
                await annotate_card(cid, config=cfg)
            except Exception as e:
                print(f"[annotate-lab] {cid} crashed: {e}", flush=True)
        fresh = store.get(cid) or {}
        src = str(fresh.get("annotate_source") or "")
        st = str(fresh.get("annotate_status") or "")
        if st == ST_DONE and src == "llm":
            ok += 1
        else:
            fail += 1
            if st != ST_DONE:
                _fill_local_fallback(fresh, str(fresh.get("content") or ""))
                fresh["annotate_status"] = ST_DONE
                fresh["annotate_source"] = fresh.get("annotate_source") or "local_fallback"
                store.save(fresh)
        idx = fresh.get("segment_index")
        print(
            f"[annotate-lab] #{idx} {st}/{src} {fresh.get('title')}",
            flush=True,
        )

    await asyncio.gather(*[_one(c) for c in cards])

    rows = []
    for c in sorted(store.list_all(), key=lambda x: int(x.get("segment_index") or 0)):
        rows.append(
            {
                "idx": c.get("segment_index"),
                "id": c.get("id"),
                "source": c.get("annotate_source"),
                "title": c.get("title"),
                "summary": c.get("summary"),
                "category": c.get("category"),
                "labels": c.get("topic_labels") or [],
            }
        )
    out = os.path.join(OUTPUT_DIR, "corpus_qa", "lab_annotate.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"ok": ok, "fallback": fail, "rows": rows}, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"[annotate-lab] llm={ok} fallback={fail} wrote {out}", flush=True)
    return {"ok": ok, "fallback": fail, "n": len(rows)}


def main() -> int:
    _setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=4)
    args = ap.parse_args()
    asyncio.run(annotate_lab(concurrency=args.concurrency))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
