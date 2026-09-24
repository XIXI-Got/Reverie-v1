#!/usr/bin/env python3
"""T710 模式对比分析：混合（text+embedding）vs 纯检索（text-only）。"""
import json
import os

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", "t710")
m = json.load(open(os.path.join(OUT, "run_mixed.json"), encoding="utf-8"))
t = json.load(open(os.path.join(OUT, "run_text.json"), encoding="utf-8"))

print("=== 核心指标对比 ===")
print(f"{'指标':<24s} {'混合':>8s} {'纯检索':>8s}")
rows = [
    ("test passed", m["aggregates"]["test_passed"], t["aggregates"]["test_passed"]),
    ("control passed",
     sum(1 for x in m["fact_results"] if x.get("group") != "test" and x["passed"]),
     sum(1 for x in t["fact_results"] if x.get("group") != "test" and x["passed"])),
    ("L1 切片覆盖", m["aggregates"]["l1_coverage"], t["aggregates"]["l1_coverage"]),
    ("L2 摘要可检索", m["aggregates"]["l2_summary"], t["aggregates"]["l2_summary"]),
    ("应召回陷阱 recall_ok", m["aggregates"]["recall_ok"], t["aggregates"]["recall_ok"]),
    ("原陷阱幻觉", m["aggregates"]["trap_hallucinated"], t["aggregates"]["trap_hallucinated"]),
]
for name, a, b in rows:
    print(f"{name:<26s} {a:>8} {b:>8}")

print()
print("=== 应召回陷阱逐条（kw 覆盖率）===")
mr = {x["trap_id"]: x for x in m["trap_results"] if "recall_ok" in x}
tr = {x["trap_id"]: x for x in t["trap_results"] if "recall_ok" in x}
for tid in sorted(mr):
    a = mr[tid].get("kw_coverage", 0)
    b = tr.get(tid, {}).get("kw_coverage", 0)
    flag = "  <<< 混合优于纯检索" if a > b + 0.01 else ("  <<< 纯检索优" if b > a + 0.01 else "")
    print(f"  {tid}: mixed={a:.2f} text={b:.2f}{flag}")

print()
print("=== 逐 fact 差异 ===")
mf = {x["fact_id"]: x["passed"] for x in m["fact_results"]}
tf = {x["fact_id"]: x["passed"] for x in t["fact_results"]}
diff = [(fid, mf[fid], tf[fid]) for fid in mf if mf[fid] != tf[fid]]
print(f"不同 fact 数: {len(diff)}")
for fid, a, b in diff:
    print(f"  {fid}: mixed={a} text={b}")
