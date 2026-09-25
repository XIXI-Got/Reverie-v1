#!/usr/bin/env python3
"""帕累托前沿：B@0.50 浮现率 vs 干扰（每查询 ≥门控 卡数）。
读 score_data.json，输出前沿表（同等干扰下最大 B 浮现率的组合）。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))

from score_pipeline import OUT, apply_formula_params  # noqa: E402

CAL_LOWS = [0.10, 0.15, 0.20, 0.25, 0.30]
CAL_HIGHS = [0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85]
W_IMPS = [0.0, 0.05, 0.1, 0.2]
W_RECS = [0.0, 0.05, 0.1]
GATE = 0.50


def norm_of(r, cl, ch, wi, wr):
    return apply_formula_params(r["text_norm"], r["raw_emb"], r["imp"], r["rec"], cl, ch, wi, wr)


def main() -> int:
    d = json.load(open(os.path.join(OUT, "score_data.json"), encoding="utf-8"))
    test_rows = [r for r in d["fact_rows"] if r["group"] == "test"]
    assoc_rows = d["assoc_rows"]
    noise_cands = d["noise_candidates"]
    noise_queries = list(noise_cands.keys())

    rows = []
    for cl in CAL_LOWS:
        for ch in CAL_HIGHS:
            for wi in W_IMPS:
                for wr in W_RECS:
                    t_pass = sum(1 for r in test_rows if norm_of(r, cl, ch, wi, wr) >= GATE)
                    noise_per = []
                    for q in noise_queries:
                        ranked = sorted(noise_cands[q],
                                        key=lambda c: norm_of(c, cl, ch, wi, wr),
                                        reverse=True)[:20]
                        noise_per.append(sum(1 for c in ranked
                                             if norm_of(c, cl, ch, wi, wr) >= GATE))
                    rows.append({
                        "cl": cl, "ch": ch, "wi": wi, "wr": wr,
                        "b_rate": round(t_pass / len(test_rows), 4),
                        "noise": round(sum(noise_per) / len(noise_per), 2),
                        "a_045": round(sum(1 for r in assoc_rows
                                           if norm_of(r, cl, ch, wi, wr) >= 0.45) / len(assoc_rows), 3),
                    })

    # 前沿：按 noise 升序，保留 b_rate 单调不减的点
    rows.sort(key=lambda r: (r["noise"], -r["b_rate"]))
    frontier, best_rate = [], -1.0
    for r in rows:
        if r["b_rate"] > best_rate + 1e-9:
            frontier.append(r)
            best_rate = r["b_rate"]

    print("噪声(卡/查询) | B@0.50 | A@0.45 | cal_low/cal_high/w_imp/w_rec", flush=True)
    for r in frontier:
        mark = "  ← ≥70%目标" if r["b_rate"] >= 0.70 else ""
        print(f"  {r['noise']:>6}      | {r['b_rate']:.1%} | {r['a_045']:.0%} | "
              f"{r['cl']}/{r['ch']}/{r['wi']}/{r['wr']}{mark}", flush=True)

    json.dump({"gate": GATE, "frontier": frontier},
              open(os.path.join(OUT, "cal_frontier.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"-> {OUT}/cal_frontier.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
