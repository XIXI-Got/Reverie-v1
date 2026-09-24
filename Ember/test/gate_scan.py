#!/usr/bin/env python3
"""门控扫描评估 v2（判定标准 v4：浮现=门控触发，不是 top）：
- 每条 fact 的 L1 卡原始分量（text_norm / raw 余弦 / imp / rec）→ 合成 norm
- 合成公式与生产 search_cards_hybrid 同构（score_pipeline.apply_formula）
- 输出：score_data.json（原始分量，供 cal_scan 离线参数扫描）+ gate_scan.json + SVG
"""
import asyncio
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from score_pipeline import (  # noqa: E402
    OUT,
    apply_formula,
    load_all,
    noise_avg,
    raw_assoc_rows,
    raw_fact_rows,
    raw_noise_candidates,
    scan_table,
)

GATES = [0.45, 0.50, 0.55, 0.60, 0.65, 0.70]
NOISE_SAMPLE_N = 12


def svg_chart(path, title, series, x_labels):
    """series = [(name, color, [y...])]，y 为 0-1。"""
    W, H, PL, PB, PT, PR = 860, 460, 70, 60, 44, 240
    x = [PL + i * (W - PL - PR) / (len(x_labels) - 1) for i in range(len(x_labels))]

    def sy(y):
        return H - PB - y * (H - PT - PB)

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}">',
             f'<rect width="{W}" height="{H}" fill="white"/>',
             f'<text x="{W/2}" y="26" font-size="16" text-anchor="middle" font-family="sans-serif">{title}</text>']
    for gy in (0, 0.25, 0.5, 0.75, 1.0):
        parts.append(f'<line x1="{PL}" y1="{sy(gy):.0f}" x2="{W-PR}" y2="{sy(gy):.0f}" stroke="#e8e8e8"/>')
        parts.append(f'<text x="{PL-8}" y="{sy(gy)+4:.0f}" font-size="11" text-anchor="end">{gy:.2f}</text>')
    for i, xl in enumerate(x_labels):
        parts.append(f'<text x="{x[i]:.0f}" y="{H-PB+16}" font-size="11" text-anchor="middle">{xl}</text>')
        parts.append(f'<line x1="{x[i]:.0f}" y1="{PT}" x2="{x[i]:.0f}" y2="{H-PB}" stroke="#eee"/>')
    ly = PT + 16
    for name, color, ys in series:
        pts = " ".join(f"{x[i]:.0f},{sy(y):.0f}" for i, y in enumerate(ys))
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2"/>')
        for i, y in enumerate(ys):
            parts.append(f'<circle cx="{x[i]:.0f}" cy="{sy(y):.0f}" r="3" fill="{color}"/>')
        parts.append(f'<line x1="{W-PR+12}" y1="{ly}" x2="{W-PR+42}" y2="{ly}" stroke="{color}" stroke-width="2"/>')
        parts.append(f'<text x="{W-PR+48}" y="{ly+4}" font-size="11">{name}</text>')
        ly += 20
    parts.append("</svg>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))


async def main() -> int:
    cfg, emb, conv, facts, aq, cards = await load_all()

    fact_rows = await raw_fact_rows(cfg, emb, facts, conv, cards)
    assoc_rows = await raw_assoc_rows(cfg, emb, aq, {f["fact_id"]: f for f in facts}, conv, cards)
    sample_queries = [f["query_template"] for f in facts[:NOISE_SAMPLE_N]]
    noise_candidates = await raw_noise_candidates(cfg, emb, sample_queries)

    # ── 默认（当前 config 参数）门控扫描 ──
    scan = scan_table(fact_rows, GATES, cfg)
    sf = (cfg.get("surfacing") or {})
    noise = noise_avg(noise_candidates, 0.50,
                      float(sf.get("emb_cal_low", 0.15)), float(sf.get("emb_cal_high", 0.65)),
                      float(sf.get("score_importance_weight", 0.0)), float(sf.get("score_recency_weight", 0.0)))
    for s in scan:
        print(f"[gate] {s['gate']:.2f}: test 浮现 {s['test_surfaced']}/{s['test_total']} "
              f"({s['test_rate']:.1%}) | control {s['ctrl_surfaced']}/{s['ctrl_total']}", flush=True)
    print(f"[gate] 干扰 @0.50: {noise['avg']} 卡/查询", flush=True)
    for g in GATES:
        a_pass = sum(1 for r in assoc_rows if apply_formula(cfg, r["text_norm"], r["raw_emb"], r["imp"], r["rec"]) >= g)
        print(f"[A] 门控 {g:.2f}: 联想浮现 {a_pass}/{len(assoc_rows)}", flush=True)

    out = {
        "scan": scan,
        "fact_rows": fact_rows,
        "assoc_rows": assoc_rows,
        "noise_candidates": noise_candidates,
        "noise_at_050": noise,
        "judgment": "浮现 = L1 卡合成 norm（max(text/100, 校准余弦) + 因素）≥ 门控；"
                    "分量已存 score_data.json，cal_scan.py 可离线扫描参数",
    }
    json.dump(out, open(os.path.join(OUT, "gate_scan.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    json.dump({"fact_rows": fact_rows, "assoc_rows": assoc_rows,
               "noise_candidates": noise_candidates, "sample_queries": sample_queries},
              open(os.path.join(OUT, "score_data.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    svg_chart(os.path.join(OUT, "gate_scan.svg"), "门控扫描：test 事实浮现率（合成 norm ≥ 门控）",
              [("test 浮现率", "#1f77b4", [s["test_rate"] for s in scan]),
               ("control 浮现率", "#ff7f0e",
                [round(s["ctrl_surfaced"] / max(s["ctrl_total"], 1), 4) for s in scan])],
              [f"{g:.2f}" for g in GATES])
    print(f"[gate] DONE -> {OUT}/gate_scan.json + gate_scan.svg + score_data.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
