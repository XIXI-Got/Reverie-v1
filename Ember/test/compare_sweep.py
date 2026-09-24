#!/usr/bin/env python3
"""对比 emerge_scan 与 sweep 复刻的 top3，定位 recall 17 vs 14 的差异"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_surfacing import CardSurfacing  # noqa: E402
import score_sweep as sw  # noqa: E402

es = json.load(open(os.path.join(ROOT, "test", "output", "t710", "emerge_scan.json"), encoding="utf-8"))
es_map = {r["id"]: r for r in es["rows"]}

cfg = load_config()
sf = CardSurfacing(cfg)
corpus = json.load(open(os.path.join(ROOT, "test", "data-t710", "corpus_710.json"), encoding="utf-8"))
conv = corpus["conversation"]
facts = {f["fact_id"]: f for f in corpus["facts"] + corpus["control_facts"]}
cards = [c for c in sf.cards.list_all() if sf._card_retrievable(c)]

mismatch = 0
for fid in [f["fact_id"] for f in corpus["facts"]]:
    r = es_map[fid]
    real_top3 = {h["id"] for h in r["top3"]}
    q = r["query"]
    ranked = sf.matching_cards(q, limit=20)
    my_top3 = {str(c.get("id")) for _, c in ranked[:3]}
    if r["recall_at3"] and not (r["l1_card"] in my_top3):
        mismatch += 1
        print(f"[{fid}] {q[:30]} | 真实 top3 含事实卡={r['recall_at3']} 我的 top3 不含", flush=True)
        print("   真实 top3:", [h['id'][:10] + f"({h['score']})" for h in r['top3']], flush=True)
        print("   我的 top3:", [(cid[:10]) for cid in my_top3], flush=True)
print("mismatch:", mismatch, flush=True)
