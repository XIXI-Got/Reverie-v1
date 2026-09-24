#!/usr/bin/env python3
import json
d = json.load(open("test/output/t710/gate_scan.json", encoding="utf-8"))
print("=== 混合门控扫描 ===")
for s in d["scan"]:
    print(f"  gate={s['gate']}  test={s['test_surfaced']}/{s['test_total']} ({s['test_rate']:.1%})  ctrl={s['ctrl_surfaced']}/{s['ctrl_total']}")
print("干扰@0.50:", d.get("noise_at_050"), "| 判定:", d.get("judgment", "")[:80])
