#!/usr/bin/env python3
"""全门控 0–1 曲线（0.05 步进）：
- 序列：B 优化后 / B 优化前 / A 优化后 / A 优化前 / 噪声占比-优化后 / 噪声占比-优化前
- 噪声占比 = 每查询 top-20 中 ≥门控 的卡数 / 20
- 可选多组校准参数对比（输出每组曲线，供选参）
用法: python test/gate_curve_01.py [cal_low] [cal_high]
输出: test/output/t710/gate_curve_01.json（含全部序列 + 各参数组曲线）
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))

from score_pipeline import OUT, apply_formula_params  # noqa: E402

GATES = [round(i * 0.05, 2) for i in range(21)]  # 0.00 .. 1.00
CAL_SETS = [
    {"cal_low": 0.15, "cal_high": 0.65},
    {"cal_low": 0.10, "cal_high": 0.70},
    {"cal_low": 0.20, "cal_high": 0.60},
    {"cal_low": 0.25, "cal_high": 0.55},
    {"cal_low": 0.30, "cal_high": 0.50},
]


def raw_norm(r):
    """优化前公式：max(text_norm, raw_emb)，无校准无因素。"""
    return max(r["text_norm"], r["raw_emb"])


def main() -> int:
    d = json.load(open(os.path.join(OUT, "score_data.json"), encoding="utf-8"))
    test = [r for r in d["fact_rows"] if r["group"] == "test"]
    assoc = d["assoc_rows"]
    noise = d["noise_candidates"]
    qs = list(noise.keys())
    cal_low_arg, cal_high_arg = None, None
    if len(sys.argv) >= 3:
        cal_low_arg, cal_high_arg = float(sys.argv[1]), float(sys.argv[2])

    sets = CAL_SETS
    if cal_low_arg is not None:
        sets = [{"cal_low": cal_low_arg, "cal_high": cal_high_arg}]

    out = {"gates": GATES, "curves": {}, "noise_ratio_note":
           "噪声占比 = 每查询 top-20 中合成 norm ≥ 门控 的卡数 / 20（12 条样本查询均值）"}

    for s in sets:
        cl, ch = s["cal_low"], s["cal_high"]
        tag = f"after cal{cl}/{ch}"
        f_after = lambda r: apply_formula_params(
            r["text_norm"], r["raw_emb"], r["imp"], r["rec"], cl, ch, 0.0, 0.0)
        curves = {"b_after": [], "b_before": [], "a_after": [], "a_before": [],
                  "noise_after": [], "noise_before": []}
        for g in GATES:
            curves["b_after"].append(round(sum(1 for r in test if f_after(r) >= g) / len(test), 4))
            curves["b_before"].append(round(sum(1 for r in test if raw_norm(r) >= g) / len(test), 4))
            curves["a_after"].append(round(sum(1 for r in assoc if f_after(r) >= g) / len(assoc), 4))
            curves["a_before"].append(round(sum(1 for r in assoc if raw_norm(r) >= g) / len(assoc), 4))
            per_a, per_b = [], []
            for q in qs:
                ranked_a = sorted(noise[q], key=f_after, reverse=True)[:20]
                ranked_b = sorted(noise[q], key=lambda c: raw_norm(c), reverse=True)[:20]
                per_a.append(sum(1 for c in ranked_a if f_after(c) >= g) / 20)
                per_b.append(sum(1 for c in ranked_b if raw_norm(c) >= g) / 20)
            curves["noise_after"].append(round(sum(per_a) / len(per_a), 4))
            curves["noise_before"].append(round(sum(per_b) / len(per_b), 4))
        out["curves"][tag] = curves
        b50 = curves["b_after"][GATES.index(0.50)]
        n50 = curves["noise_after"][GATES.index(0.50)]
        print(f"[01] {tag}: B@0.50={b50:.1%}  噪声占比@0.50={n50:.1%} "
              f"(={round(n50*20,2)} 卡/20)", flush=True)

    json.dump(out, open(os.path.join(OUT, "gate_curve_01.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"-> {OUT}/gate_curve_01.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
