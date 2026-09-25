#!/usr/bin/env python3
"""分析 run2 卡片原因/区间分布（P0-1 v2 结果评估）。"""
import json
import os
import sys

s = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", "p0_1_slice_summary_run2.json"), encoding="utf-8"))
if len(sys.argv) > 1:
    s = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", sys.argv[1]), encoding="utf-8"))
print("=== final cards ===")
for c in s["final_cards"]:
    title = (c.get("title") or "")[:26]
    print(f"  {c['id'][:16]} idx={c['segment_index']} nodes={c['node_start']}-{c['node_end']} "
          f"status={c['annotate_status']} reason={c['annotate_reason']} src={c.get('annotate_source')} title={title}")
print()
print("=== per-turn new cards (reason) ===")
for t in s["turns"]:
    for nc in t["new_cards"]:
        print(f"  turn {t['turn']:2d} {t['topic']}: card nodes={nc['node_start']}-{nc['node_end']} reason={nc['annotate_reason']}")
