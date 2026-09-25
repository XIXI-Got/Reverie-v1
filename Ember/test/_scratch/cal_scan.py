#!/usr/bin/env python3
"""离线参数扫描（②③④ 定参）：
读取 gate_scan.py 产出的 score_data.json 原始分量，遍历
  cal_low × cal_high × w_imp × w_rec
合成 norm（与生产同构），对 B 类（65 test facts）与 A 类（10 assoc）按门控统计浮现率，
并用 top-20 候选并集量化干扰。选参目标（用户口径）：
  B 类 @0.50 门控浮现率 ≥ 0.70（目标），干扰（每查询 ≥ 门控 卡数）尽可能低。
输出：cal_scan.json + cal_scan.svg + 推荐参数（可直接写入 config）。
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
CAL_LOWS = [0.10, 0.15, 0.20, 0.25]
CAL_HIGHS = [0.55, 0.60, 0.65, 0.70, 0.75, 0.80]
W_IMPS = [0.0, 0.1, 0.2, 0.3]
W_RECS = [0.0, 0.05, 0.1]
TARGET_RATE = 0.70
TARGET_GATE = 0.50


def load():
    return json.load(open(os.path.join(OUT, "score_data.json"), encoding="utf-8"))


def norm_of(r, cl, ch, wi, wr):
    return apply_formula_params(r["text_norm"], r["raw_emb"], r["imp"], r["rec"], cl, ch, wi, wr)


def main() -> int:
    d = load()
    test_rows = [r for r in d["fact_rows"] if r["group"] == "test"]
    ctrl_rows = [r for r in d["fact_rows"] if r["group"] != "test"]
    assoc_rows = d["assoc_rows"]
    noise_cands = d["noise_candidates"]
    noise_queries = list(noise_cands.keys())

    combos = []
    for cl in CAL_LOWS:
        for ch in CAL_HIGHS:
            for wi in W_IMPS:
                for wr in W_RECS:
                    t_pass = sum(1 for r in test_rows if norm_of(r, cl, ch, wi, wr) >= TARGET_GATE)
                    t_rate = t_pass / max(len(test_rows), 1)
                    c_pass = sum(1 for r in ctrl_rows if norm_of(r, cl, ch, wi, wr) >= TARGET_GATE)
                    a_pass = sum(1 for r in assoc_rows if norm_of(r, cl, ch, wi, wr) >= 0.45)
                    noise_per = []
                    for q in noise_queries:
                        # 与生产同构：按合成 norm 排序取 top-20，再统计 ≥ 门控 的卡数
                        ranked = sorted(
                            noise_cands[q],
                            key=lambda c: norm_of(c, cl, ch, wi, wr),
                            reverse=True,
                        )[:20]
                        noise_per.append(sum(
                            1 for c in ranked
                            if norm_of(c, cl, ch, wi, wr) >= TARGET_GATE))
                    noise_avg = sum(noise_per) / max(len(noise_per), 1)
                    combos.append({
                        "cal_low": cl, "cal_high": ch, "w_imp": wi, "w_rec": wr,
                        "b_rate_050": round(t_rate, 4), "b_pass": t_pass, "b_total": len(test_rows),
                        "ctrl_rate_050": round(c_pass / max(len(ctrl_rows), 1), 4),
                        "a_rate_045": round(a_pass / max(len(assoc_rows), 1), 4),
                        "noise_050": round(noise_avg, 2),
                    })

    # 选参：优先 B@0.50 ≥ 目标，其次噪声最小，再其次 B 浮现率最高
    reach = [c for c in combos if c["b_rate_050"] >= TARGET_RATE]
    pool = reach if reach else combos
    pool = sorted(pool, key=lambda c: (c["noise_050"], -c["b_rate_050"]))
    best = pool[0]

    print(f"[cal] 组合数 {len(combos)}，达成 B@0.50≥{TARGET_RATE:.0%} 的组合 {len(reach)}", flush=True)
    print(f"[cal] 推荐: cal_low={best['cal_low']} cal_high={best['cal_high']} "
          f"w_imp={best['w_imp']} w_rec={best['w_rec']}", flush=True)
    print(f"[cal]   B@0.50={best['b_rate_050']:.1%} ({best['b_pass']}/{best['b_total']}) "
          f"control@0.50={best['ctrl_rate_050']:.1%} A@0.45={best['a_rate_045']:.1%} "
          f"干扰@0.50={best['noise_050']} 卡/查询", flush=True)

    # 推荐组合的完整门控曲线
    curve = []
    for g in GATES:
        t_pass = sum(1 for r in test_rows if norm_of(r, best["cal_low"], best["cal_high"],
                                                     best["w_imp"], best["w_rec"]) >= g)
        a_pass = sum(1 for r in assoc_rows if norm_of(r, best["cal_low"], best["cal_high"],
                                                      best["w_imp"], best["w_rec"]) >= g)
        curve.append({"gate": g, "b_rate": round(t_pass / max(len(test_rows), 1), 4),
                      "a_rate": round(a_pass / max(len(assoc_rows), 1), 4)})
    print("[cal] 推荐组合门控曲线:", json.dumps(curve, ensure_ascii=False), flush=True)

    top = sorted(combos, key=lambda c: (c["noise_050"], -c["b_rate_050"]))[:12]
    out = {"target": {"gate": TARGET_GATE, "rate": TARGET_RATE},
           "best": best, "curve": curve, "top12": top, "all": len(combos),
           "recommend_config": {
               "surfacing.emb_cal_low": best["cal_low"],
               "surfacing.emb_cal_high": best["cal_high"],
               "surfacing.score_importance_weight": best["w_imp"],
               "surfacing.score_recency_weight": best["w_rec"],
           }}
    json.dump(out, open(os.path.join(OUT, "cal_scan.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"[cal] DONE -> {OUT}/cal_scan.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
