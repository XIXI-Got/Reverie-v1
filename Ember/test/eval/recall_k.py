#!/usr/bin/env python3
"""事实卡召回@K：emerge 通道，K 从 1 到全量，看"保证事实卡都在"需要多大的候选池。"""
import json
import os
import sys

EVAL_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.dirname(EVAL_DIR)
ROOT = os.path.dirname(TEST_DIR)
sys.path.insert(0, TEST_DIR)
sys.path.insert(0, EVAL_DIR)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(TEST_DIR, "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_surfacing import CardSurfacing  # noqa: E402
from score_pipeline import l1_card_for  # noqa: E402

CORPUS = os.path.join(TEST_DIR, "data-t710", "corpus_710.json")

cfg = load_config()
sf = CardSurfacing(cfg)
corpus = json.load(open(CORPUS, encoding="utf-8"))
conv = corpus["conversation"]
facts = corpus["facts"]
cards = [c for c in sf.cards.list_all() if sf._card_retrievable(c)]
N = len(cards)

ranks = []
for f in facts:
    l1, _ = l1_card_for(f, conv, cards)
    l1_id = str((l1 or {}).get("id") or "")
    ranked = sf.matching_cards(f["query_template"], limit=N)
    r = next((i for i, (s, c) in enumerate(ranked, 1) if str(c.get("id")) == l1_id), None)
    ranks.append((f["fact_id"], r))

print(f"可检索卡总数 N={N}", flush=True)
for K in [1, 3, 5, 10, 20, 50, N]:
    hit = sum(1 for _, r in ranks if r is not None and r <= K)
    print(f"  recall@{K:<4}: {hit}/65 ({hit/65:.1%})", flush=True)
miss = [fid for fid, r in ranks if r is None]
print(f"  完全不在候选池（score=0 且无 find 命中）的事实: {len(miss)} {miss}", flush=True)
