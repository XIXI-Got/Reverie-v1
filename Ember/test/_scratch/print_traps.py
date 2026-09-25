#!/usr/bin/env python3
import json
d = json.load(open("test/output/t710/run_mixed.json", encoding="utf-8"))
print("=== 陷阱失败项 ===")
for t in d["trap_results"]:
    if "recall_ok" in t and not t["recall_ok"]:
        print("  应召回 FAIL:", t["trap_id"], "kw=", t.get("kw_coverage"), "returned=", t.get("returned"))
    if "no_recall_ok" in t and not t["no_recall_ok"]:
        print("  不召回 LEAK:", t["trap_id"], t.get("leaked"))
    if "hallucinated" in t and t.get("hallucinated"):
        print("  原陷阱 HALLUC:", t.get("trap_id"), t.get("leaked"))
print("done")
