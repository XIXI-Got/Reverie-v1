#!/usr/bin/env python3
"""打印 score_sweep.json 结果"""
import json

d = json.load(open("test/output/t710/score_sweep.json", encoding="utf-8"))
print("baseline:", d["baseline"], flush=True)
print("best grid:", d["best"], flush=True)
print("\n=== 1-D 敏感性（recall@3 / gate@0.5 / 平均排名 / 噪声）===", flush=True)
for r in d["sensitivity"]:
    print(f"  {r['param']}={r['value']:<3} rec3={r['recall_at3']:<3} gate={r['gate_050']:<3} "
          f"meanrank={r['mean_rank']:<6} noise={r['noise_avg']}", flush=True)
