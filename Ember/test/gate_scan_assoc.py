#!/usr/bin/env python3
"""A 类联想查询门控扫描 v2：10 条自然陈述句 → 对应 fact 的 L1 卡合成 norm ≥ 门控？
分量与合成公式共用 score_pipeline（与生产 search_cards_hybrid 同构）。"""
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
    raw_assoc_rows,
)

GATES = [0.45, 0.50, 0.55, 0.60, 0.65, 0.70]


async def main() -> int:
    cfg, emb, conv, facts, aq, cards = await load_all()
    fact_map = {f["fact_id"]: f for f in facts}
    rows = await raw_assoc_rows(cfg, emb, aq, fact_map, conv, cards)

    for r in rows:
        norm = apply_formula(cfg, r["text_norm"], r["raw_emb"], r["imp"], r["rec"])
        print(f"[A] {r['id']} {r['fact_id']} norm={norm:.3f} "
              f"(text={r['text_norm']:.3f} emb={r['raw_emb']:.3f}) | {r['text'][:34]}", flush=True)

    print()
    scan = []
    for g in GATES:
        passed = sum(1 for r in rows
                     if apply_formula(cfg, r["text_norm"], r["raw_emb"], r["imp"], r["rec"]) >= g)
        scan.append({"gate": g, "surfaced": passed, "total": len(rows)})
        print(f"[A] 门控 {g:.2f}: 联想浮现 {passed}/{len(rows)}", flush=True)

    out = {"rows": rows, "scan": scan,
           "judgment": "A 类联想查询：对应 L1 卡合成 norm ≥ 门控 = 联想浮现（公式同生产）"}
    json.dump(out, open(os.path.join(OUT, "gate_scan_assoc.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
