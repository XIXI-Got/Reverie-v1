#!/usr/bin/env python3
"""排查 (无L1卡)：C001 / F003 / F026 注入文本是否在任何卡的 content/excerpt 中。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_store import CardStore  # noqa: E402
from score_pipeline import keyword_groups, group_hit  # noqa: E402

corpus = json.load(open(os.path.join(ROOT, "test", "data-t710", "corpus_710.json"), encoding="utf-8"))
conv = corpus["conversation"]
facts = {f["fact_id"]: f for f in corpus["facts"] + corpus["control_facts"]}
store = CardStore(load_config())
cards = store.list_all()

for fid in ["C001", "F003", "F026", "F034"]:
    f = facts[fid]
    groups = keyword_groups(f)
    inj = f.get("injected_at_turns") or []
    if isinstance(inj, (int, float)):
        inj = [int(inj)]
    src = []
    for tn in inj:
        for row in conv:
            if row.get("turn") == int(tn) and row.get("role") == "user":
                src.append(str(row.get("text") or ""))
    print(f"\n[{fid}] inj_turns={inj} 注入文本: {src[0][:60] if src else '(无)'}", flush=True)
    print(f"   keywords: {groups[:6]}", flush=True)
    best = None
    for c in cards:
        blob = (str(c.get("content") or "") + " " + str(c.get("excerpt") or "")).lower()
        for st in src:
            if st and st.lower() in blob:
                best = ("exact", c.get("id"), c.get("title"))
        hit = group_hit(groups, blob)
        if groups and hit >= max(1, len(groups) // 2) and best is None:
            best = ("weak", c.get("id"), c.get("title"))
    print(f"   L1 匹配: {best}", flush=True)
    # 找关键词覆盖最高的卡
    top = sorted(((group_hit(groups, str(c.get('content') or '') + ' ' + str(c.get('excerpt') or '')), c) for c in cards), reverse=True)[:2]
    for cov, c in top:
        print(f"   最高覆盖 {cov}/{len(groups)}: {c.get('id')} | {str(c.get('title'))[:40]}", flush=True)
