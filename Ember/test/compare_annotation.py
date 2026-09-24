#!/usr/bin/env python3
"""摘要规则调整前后对比（混合模式，同 store）。"""
import json
import os

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", "t710")
m1 = json.load(open(os.path.join(OUT, "run_mixed.json"), encoding="utf-8"))
m2 = json.load(open(os.path.join(OUT, "run_mixed2.json"), encoding="utf-8"))
rr = json.load(open(os.path.join(OUT, "reannotate_result.json"), encoding="utf-8"))

print("=== 摘要规则调整前后对比（混合模式，同 183 卡）===")
print(f"{'指标':<20s} {'调整前':>8s} {'调整后':>8s}")
rows = [
    ("test passed", m1["aggregates"]["test_passed"], m2["aggregates"]["test_passed"]),
    ("L1 切片覆盖", m1["aggregates"]["l1_coverage"], m2["aggregates"]["l1_coverage"]),
    ("L2 摘要可检索", m1["aggregates"]["l2_summary"], m2["aggregates"]["l2_summary"]),
    ("应召回陷阱", m1["aggregates"]["recall_ok"], m2["aggregates"]["recall_ok"]),
]
for name, a, b in rows:
    print(f"{name:<22s} {a:>8} {b:>8}")

print()
print("=== 重标注 title 变化抽样（前 12 条）===")
for r in rr[:12]:
    print(f"  {str(r['old_title'])[:24]} -> {str(r['new_title'])[:30]}")

# L2 变化明细：哪些 fact 从 L2=False 变 True
f1 = {x["fact_id"]: x for x in m1["fact_results"]}
f2 = {x["fact_id"]: x for x in m2["fact_results"]}
improved = [fid for fid in f1 if (not f1[fid]["l2_summary"]) and f2[fid]["l2_summary"]]
print()
print(f"L2 从 False→True 的 fact: {len(improved)} 个: {improved[:20]}")
