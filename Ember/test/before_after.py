#!/usr/bin/env python3
"""Before/After 对比（全部从 score_data.json 离线合成）：
  before = ①后 ②④前：norm = max(text_norm, raw_emb)，无校准无因素（= v2.1 混合分）
  after1 = cal 0.20/0.65 + w_imp 0.1（②+④）
  after2 = cal 0.30/0.55 + w_imp 0.05（②+④，最小干扰达标）
输出 test/output/t710/before_after.json
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))

from score_pipeline import OUT, apply_formula_params  # noqa: E402

GATES = [0.45, 0.50, 0.55, 0.60, 0.65, 0.70]
CANDIDATES = {
    "before (①后·②④前)": dict(cl=None, ch=None, wi=0.0, wr=0.0, raw=True),
    "after1 cal.20/.65+imp.10": dict(cl=0.20, ch=0.65, wi=0.1, wr=0.0),
    "after2 cal.30/.55+imp.05": dict(cl=0.30, ch=0.55, wi=0.05, wr=0.0),
    "after3 cal.15/.65 (纯校准)": dict(cl=0.15, ch=0.65, wi=0.0, wr=0.0),
}


def norm_of(r, p):
    if p.get("raw"):
        return max(r["text_norm"], r["raw_emb"])
    return apply_formula_params(r["text_norm"], r["raw_emb"], r["imp"], r["rec"],
                                p["cl"], p["ch"], p["wi"], p["wr"])


def main() -> int:
    d = json.load(open(os.path.join(OUT, "score_data.json"), encoding="utf-8"))
    test_rows = [r for r in d["fact_rows"] if r["group"] == "test"]
    ctrl_rows = [r for r in d["fact_rows"] if r["group"] != "test"]
    assoc_rows = d["assoc_rows"]
    noise_cands = d["noise_candidates"]

    out = {"b_curve": {}, "a_curve": {}, "noise_curve": {}, "b_at_050": {}, "a_at_050": {},
           "a_at_045": {}, "ctrl_at_050": {}}
    for name, p in CANDIDATES.items():
        b_curve, a_curve, noise_curve = [], [], []
        for g in GATES:
            b_curve.append(round(sum(1 for r in test_rows if norm_of(r, p) >= g) / len(test_rows), 4))
            a_curve.append(round(sum(1 for r in assoc_rows if norm_of(r, p) >= g) / len(assoc_rows), 4))
            per = []
            for q, cands in noise_cands.items():
                ranked = sorted(cands, key=lambda c: norm_of(c, p), reverse=True)[:20]
                per.append(sum(1 for c in ranked if norm_of(c, p) >= g))
            noise_curve.append(round(sum(per) / len(per), 2))
        out["b_curve"][name] = b_curve
        out["a_curve"][name] = a_curve
        out["noise_curve"][name] = noise_curve
        out["b_at_050"][name] = b_curve[GATES.index(0.50)]
        out["a_at_050"][name] = a_curve[GATES.index(0.50)]
        out["a_at_045"][name] = a_curve[GATES.index(0.45)]
        out["ctrl_at_050"][name] = round(sum(1 for r in ctrl_rows if norm_of(r, p) >= 0.50) / len(ctrl_rows), 4)
        print(f"[BA] {name}: B@.50={b_curve[GATES.index(0.50)]:.1%} A@.45={a_curve[GATES.index(0.45)]:.0%} "
              f"A@.50={a_curve[GATES.index(0.50)]:.0%} ctrl@.50={out['ctrl_at_050'][name]:.0%} "
              f"noise@.50={noise_curve[GATES.index(0.50)]}", flush=True)

    json.dump(out, open(os.path.join(OUT, "before_after.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"-> {OUT}/before_after.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
