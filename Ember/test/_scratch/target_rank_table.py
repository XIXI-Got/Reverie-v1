#!/usr/bin/env python3
"""表② 目标卡在 top 几（评分点维度，双通道口径）：
每评分点：事实卡 id + emerge 文本分 + emerge 排名 + 是否 top3 + 混合端点排名 + 是否 top3 + 浮现≥0.5
另输出逆推分析：未进 top3 的 B 类事实中，事实卡文本分=0（公式不可及）vs >0（可重排）的分布。
输出: test/output/t710/target_card_rank.csv
"""
import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_surfacing import CardSurfacing, _score_card  # noqa: E402
from score_pipeline import OUT, l1_card_for  # noqa: E402

CORPUS = os.path.join(ROOT, "test", "data-t710", "corpus_710.json")
AQ_PATH = os.path.join(ROOT, "test", "assoc_queries.json")
GATE = 0.50


def main() -> int:
    cfg = load_config()
    surfacing = CardSurfacing(cfg)
    corpus = json.load(open(CORPUS, encoding="utf-8"))
    conv = corpus["conversation"]
    facts = corpus["facts"] + corpus["control_facts"]
    aq = json.load(open(AQ_PATH, encoding="utf-8"))
    cards = surfacing.cards.list_all()
    facts_by_id = {f["fact_id"]: f for f in facts}

    # 混合端点 top-3（run_mixed.json 最近一次）
    mixed = json.load(open(os.path.join(OUT, "run_mixed.json"), encoding="utf-8"))
    mixed_by_fact = {r["fact_id"]: r for r in mixed["fact_results"]}

    points = []
    for f in facts:
        l1, _ = l1_card_for(f, conv, cards)
        points.append((f["fact_id"], f["query_template"], "B", l1))
    for a in aq.get("queries") or []:
        l1, _ = l1_card_for(facts_by_id[a["fact_id"]], conv, cards)
        points.append((a["id"], a["text"], "A", l1))

    rows = []
    for pid, q, ptype, l1_card in points:
        l1_id = str(l1_card.get("id") or "") if l1_card else ""
        ranked = surfacing.matching_cards(q, limit=20)
        emerge_rank = None
        emerge_score = None
        for i, (s, c) in enumerate(ranked, 1):
            if str(c.get("id") or "") == l1_id:
                emerge_rank = i
                emerge_score = s
                break
        if l1_card and emerge_score is None:
            emerge_score = _score_card(l1_card, q, cfg)
        emerge_norm = min(1.0, emerge_score / 100.0) if emerge_score is not None else 0.0

        mr = mixed_by_fact.get(pid) or {}
        m_top = mr.get("top") or []
        m_rank = None
        for i, h in enumerate(m_top, 1):
            if str(h.get("id") or "") == l1_id:
                m_rank = i
                break

        rows.append({
            "评分点": pid, "类型": ptype, "查询": q, "事实卡": l1_id or "(无L1卡)",
            "emerge文本分": round(emerge_norm, 3),
            "emerge排名": emerge_rank if emerge_rank else (">20" if l1_card else "-"),
            "emerge在top3": "是" if (emerge_rank and emerge_rank <= 3) else "否",
            "混合端点排名": m_rank if m_rank else (">3" if l1_card else "-"),
            "混合在top3": "是" if (m_rank and m_rank <= 3) else "否",
            "浮现≥0.5(emerge)": "是" if emerge_norm >= GATE else "否",
        })

    csv_path = os.path.join(OUT, "target_card_rank.csv")
    fields = ["评分点", "类型", "查询", "事实卡", "emerge文本分", "emerge排名", "emerge在top3",
              "混合端点排名", "混合在top3", "浮现≥0.5(emerge)"]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    # ── 逆推分析（方向 a 的数据基础）──
    b_test = [r for r in rows if r["类型"] == "B" and r["评分点"].startswith("F")]
    not_top3 = [r for r in b_test if r["emerge在top3"] == "否"]
    zero_score = [r for r in not_top3 if r["emerge文本分"] == 0.0]
    low_score = [r for r in not_top3 if 0.0 < r["emerge文本分"] < GATE]
    gate_pass_not_top3 = [r for r in not_top3 if r["emerge文本分"] >= GATE]
    print(f"\n[逆推] B 类事实共 {len(b_test)}，未进 emerge top3 的 {len(not_top3)} 条：", flush=True)
    print(f"  文本分=0（公式不可及，只能靠别的通道）: {len(zero_score)} 条", flush=True)
    print(f"  0<文本分<0.5（有信号但不够，可调权重）: {len(low_score)} 条", flush=True)
    print(f"  文本分≥0.5 却仍不在 top3（被更高分卡压住，纯排序问题）: {len(gate_pass_not_top3)} 条", flush=True)
    print(f"  top3 内的事实卡中，emerge 排名分布:", flush=True)
    in3 = [r for r in b_test if r["emerge在top3"] == "是"]
    from collections import Counter
    print("   ", dict(sorted(Counter(r["emerge排名"] for r in in3).items())), flush=True)
    print(f"-> {csv_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
