#!/usr/bin/env python3
"""② 修正后的纯校准参数重选：w_imp=w_rec=0，只扫 (cal_low, cal_high)。
输出 test/output/t710/pure_cal_scan.json"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))

from score_pipeline import OUT, apply_formula_params  # noqa: E402

GATE = 0.50


def main() -> int:
    d = json.load(open(os.path.join(OUT, "score_data.json"), encoding="utf-8"))
    test = [r for r in d["fact_rows"] if r["group"] == "test"]
    assoc = d["assoc_rows"]
    noise = d["noise_candidates"]
    qs = list(noise.keys())

    rows = []
    for cl in [0.10, 0.15, 0.20, 0.25, 0.30]:
        for ch in [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85]:
            def f(r, cl=cl, ch=ch):
                return apply_formula_params(r["text_norm"], r["raw_emb"], r["imp"], r["rec"],
                                            cl, ch, 0.0, 0.0)
            b = sum(1 for r in test if f(r) >= GATE) / len(test)
            a45 = sum(1 for r in assoc if f(r) >= 0.45) / len(assoc)
            a50 = sum(1 for r in assoc if f(r) >= 0.50) / len(assoc)
            per = []
            for q in qs:
                ranked = sorted(noise[q], key=f, reverse=True)[:20]
                per.append(sum(1 for c in ranked if f(c) >= GATE))
            n = sum(per) / len(per)
            rows.append({"cal_low": cl, "cal_high": ch, "b_050": round(b, 4),
                         "a_045": round(a45, 4), "a_050": round(a50, 4),
                         "noise_050": round(n, 2)})
    rows.sort(key=lambda r: (r["noise_050"], -r["b_050"]))
    print("纯校准 (w_imp=w_rec=0) @0.50 门控：", flush=True)
    for r in rows:
        mark = "  ← ≥70%目标" if r["b_050"] >= 0.70 else ""
        print(f"  noise={r['noise_050']:5.2f}  B={r['b_050']:.1%}  A@.45={r['a_045']:.0%} "
              f"A@.50={r['a_050']:.0%}  cal {r['cal_low']}/{r['cal_high']}{mark}", flush=True)
    json.dump({"gate": GATE, "rows": rows},
              open(os.path.join(OUT, "pure_cal_scan.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"-> {OUT}/pure_cal_scan.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
