#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inject Shenyan 12-month corpus into an isolated Ember store.

First node is a test banner: this is NOT real memory.

Does not replay through the chat LLM. Each corpus user+ai pair is appended
to a live chain and sliced by LiveCardBridge.

Writes into the isolated lab store (test/data-memory-lab), never the live
core/buckets library.

Usage:
  python test/inject_corpus.py
  python test/inject_corpus.py --force
  python test/memory_lab.py serve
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
from _paths import DATA_DIR, OUTPUT_DIR  # noqa: E402

for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
sys.path.insert(0, ROOT)

from lab_store import default_lab_dir, ensure_lab_dir, wipe_lab_store

BUCKETS = default_lab_dir()
CONV_ID = "corpus-qa-shenyan"
MONTHS = [f"M{i}" for i in range(1, 13)]
OUT = os.path.join(OUTPUT_DIR, "corpus_qa", "inject.json")

TEST_BANNER_USER = (
    "【测试标记】这不是真实记忆，是长记忆系统的测试语料。"
    "后面注入的对话全部是评测用的虚构人物年表，不要当成用户本人的真实经历。"
)
TEST_BANNER_AI = (
    "已记下。这批内容按测试语料处理，不当作真实生活记忆。"
)
CHAIN_TITLE = "【测试语料】沈砚·全年对话（非真实记忆）"
CHAIN_SUMMARY = "长记忆系统测试语料。不是真实记忆。"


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


def load_rounds() -> list[dict]:
    rounds = []
    for m in MONTHS:
        rows = json.load(open(os.path.join(DATA_DIR, "corpus", m + "_pilot.json"), encoding="utf-8"))
        by: dict[int, dict] = {}
        for r in rows:
            tn = int(r["turn"])
            d = by.setdefault(tn, {"month": m, "turn": tn})
            d[r["role"]] = r
        for tn in sorted(by):
            d = by[tn]
            u = d.get("user") or {}
            a = d.get("ai") or {}
            rounds.append({
                "month": m,
                "turn": tn,
                "user": u.get("text") or "",
                "assistant": a.get("text") or "",
                "user_turn_id": u.get("turn_id") or "",
                "ai_turn_id": a.get("turn_id") or "",
            })
    return rounds


async def inject(*, force: bool, store: str | None = None, out: str | None = None) -> dict:
    buckets = os.path.abspath(store) if store else BUCKETS
    out_path = os.path.abspath(out) if out else OUT
    os.environ["REVERIE_BUCKETS_DIR"] = buckets
    os.environ["EMBER_LAB_STORE"] = "1"
    ensure_lab_dir(buckets)

    from utils import load_config
    from live_card_annotate import ST_DONE, _fill_local_fallback, annotate_card
    from live_card_bridge import LiveCardBridge, clear_state, flush_tail
    import live_card_bridge as lcb
    from live_chain import LiveChainStore, chain_id_for_conv
    from card_store import CardStore
    from chain_store import ChainStore

    lcb.schedule_annotate = lambda *a, **k: None  # type: ignore[assignment]

    cfg = load_config()
    cards_dir = os.path.join(buckets, "cards")
    already = os.path.isdir(cards_dir) and any(
        fn.endswith(".json") for fn in os.listdir(cards_dir)
    )
    if already and not force:
        store_obj = CardStore(cfg)
        cards = store_obj.list_all()
        print(f"[inject] reuse existing store: {len(cards)} cards in {buckets}", flush=True)
        return {"reused": True, "card_count": len(cards), "buckets": buckets}

    if force and os.path.isdir(buckets):
        wipe_lab_store(buckets)
        ensure_lab_dir(buckets)

    clear_state(CONV_ID)
    lc = LiveChainStore(cfg)
    lc.delete_chain(CONV_ID)
    cid = lc.ensure_chain(CONV_ID, title=CHAIN_TITLE)
    chain = ChainStore(cfg).get(cid) or {}
    chain["title"] = CHAIN_TITLE
    chain["summary"] = CHAIN_SUMMARY
    chain["source"] = "test_corpus"
    ChainStore(cfg).save(chain)

    bridge = LiveCardBridge(cfg)
    mapping: dict[str, int] = {}

    idx = lc.append_turn(CONV_ID, TEST_BANNER_USER, TEST_BANNER_AI)
    mapping["TEST-BANNER"] = idx
    await bridge.check_and_slice(
        CONV_ID,
        cid,
        f"[用户] {TEST_BANNER_USER}\n[助手] {TEST_BANNER_AI}",
        idx,
        user_text=TEST_BANNER_USER,
    )
    print("[inject] banner node", idx, flush=True)

    rounds = load_rounds()
    for i, row in enumerate(rounds, 1):
        node = lc.append_turn(CONV_ID, row["user"], row["assistant"])
        if row["user_turn_id"]:
            mapping[row["user_turn_id"]] = node
        if row["ai_turn_id"]:
            mapping[row["ai_turn_id"]] = node
        turn_text = ""
        if row["user"]:
            turn_text += f"[用户] {row['user']}"
        if row["assistant"]:
            if turn_text:
                turn_text += "\n\n"
            turn_text += f"[助手] {row['assistant']}"
        await bridge.check_and_slice(
            CONV_ID,
            cid,
            turn_text,
            node,
            user_text=row["user"],
        )
        if i % 200 == 0:
            print(f"[inject] {i}/{len(rounds)}", flush=True)

    await flush_tail(CONV_ID, cfg)

    store = CardStore(cfg)
    cards = store.list_all()
    print(f"[inject] annotating {len(cards)} cards (title/summary rules)", flush=True)
    for i, c in enumerate(cards, 1):
        c["annotate_status"] = "pending"
        c["annotate_attempts"] = 0
        store.save(c)
        try:
            await annotate_card(c["id"], config=cfg)
        except Exception as e:
            print(f"[inject] annotate {c.get('id')} failed: {e}", flush=True)
        if i % 10 == 0 or i == len(cards):
            print(f"[inject] annotated {i}/{len(cards)}", flush=True)
    cards = store.list_all()
    for c in cards:
        src = str(c.get("annotate_source") or "")
        if (c.get("annotate_status") or "") != ST_DONE or src != "llm":
            _fill_local_fallback(c, str(c.get("content") or ""))
            c["annotate_status"] = ST_DONE
            if src != "llm":
                c["annotate_source"] = src or "local_fallback"
            store.save(c)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    payload = {
        "conv_id": CONV_ID,
        "chain_id": cid,
        "title": CHAIN_TITLE,
        "summary": CHAIN_SUMMARY,
        "test_banner": True,
        "rounds": len(rounds),
        "card_count": len(cards),
        "turn_id_to_node": mapping,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"[inject] {len(rounds)} rounds -> {len(cards)} cards", flush=True)
    print(f"[inject] wrote {out_path}", flush=True)
    return payload


def main() -> int:
    _setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--store", default="", help="lab buckets dir (default: data-memory-lab)")
    ap.add_argument("--out", default="", help="inject mapping json path (default: inject.json)")
    args = ap.parse_args()
    asyncio.run(inject(
        force=args.force,
        store=args.store.strip() or None,
        out=args.out.strip() or None,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
