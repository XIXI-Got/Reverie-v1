#!/usr/bin/env python3
"""每卡测试数据矩阵（③）：一张卡在各测试中的表现 → CSV + JSON。
列：
  card_id, title, nodes, category, importance(1-10), annotate_source,
  L1_facts（注入文本落在这张卡的事实）, L2_pass（title+summary 关键词覆盖≥0.5 的事实/总数）,
  L3_gate_pass（其事实查询下本卡合成 norm ≥0.50 的个数/总数）, L3_norms（各事实查询 norm）,
  A_norms（A 类联想查询 → 本卡 norm）,
  trap_leak（含哪些不召回陷阱的泄漏实体词）,
  noise_hits（12 条样本查询 top-20 中本卡 ≥0.50 的次数）
输出: test/output/t710/card_test_matrix.csv（UTF-8 BOM，Excel 可直接开）+ .json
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
from card_store import CardStore  # noqa: E402
from score_pipeline import OUT, apply_formula, l1_card_for, keyword_groups, group_hit  # noqa: E402

CORPUS = os.path.join(ROOT, "test", "data-t710", "corpus_710.json")
TRAPS = os.path.join(ROOT, "test", "semantic_traps.json")
GATE = 0.50


def main() -> int:
    cfg = load_config()
    store = CardStore(cfg)
    cards = store.list_all()
    corpus = json.load(open(CORPUS, encoding="utf-8"))
    conv = corpus["conversation"]
    facts = corpus["facts"] + corpus["control_facts"]
    traps = json.load(open(TRAPS, encoding="utf-8"))
    sd = json.load(open(os.path.join(OUT, "score_data.json"), encoding="utf-8"))
    fact_rows = {r["fact_id"]: r for r in sd["fact_rows"]}
    assoc_rows = sd["assoc_rows"]
    noise_cands = sd["noise_candidates"]
    noise_queries = list(noise_cands.keys())

    # fact → L1 card 映射（exact/weak）
    fact_to_card = {}
    for f in facts:
        l1, kind = l1_card_for(f, conv, cards)
        if l1:
            fact_to_card[f["fact_id"]] = (str(l1.get("id")), kind)

    # A 类查询 → L1 卡
    assoc_to_card = {}
    for a in assoc_rows:
        assoc_to_card.setdefault(a["l1_card"], []).append(a)

    # 陷阱泄漏词
    leak_words = {}
    for t in traps.get("no_recall_traps", []):
        for w in t.get("leak_entities") or []:
            leak_words.setdefault(str(w).lower(), t["trap_id"])

    # 噪声候选集（每查询 top-20 并集）里本卡是否 ≥0.50
    noise_by_card = {}
    for q in noise_queries:
        ranked = sorted(noise_cands[q], key=lambda c: apply_formula(
            cfg, c["text_norm"], c["raw_emb"], c["imp"], c["rec"]), reverse=True)[:20]
        for c in ranked:
            cid = c["l1_card"]
            if not cid:
                continue
            if apply_formula(cfg, c["text_norm"], c["raw_emb"], c["imp"], c["rec"]) >= GATE:
                noise_by_card[cid] = noise_by_card.get(cid, 0) + 1

    rows = []
    for card in cards:
        cid = str(card.get("id") or "")
        title = str(card.get("title") or "")
        summary = str(card.get("summary") or "")
        blob = (title + " " + summary).lower()

        l1_facts = [fid for fid, (c, k) in fact_to_card.items() if c == cid]
        l1_kinds = {fid: fact_to_card[fid][1] for fid in l1_facts}

        l2_pass, l2_total = 0, 0
        l3_norms, l3_pass = {}, 0
        for fid in l1_facts:
            f = next(x for x in facts if x["fact_id"] == fid)
            groups = keyword_groups(f)
            if groups:
                l2_total += 1
                cov = group_hit(groups, blob) / len(groups)
                if cov >= 0.5:
                    l2_pass += 1
            r = fact_rows[fid]
            norm = apply_formula(cfg, r["text_norm"], r["raw_emb"], r["imp"], r["rec"])
            l3_norms[fid] = round(norm, 3)
            if norm >= GATE:
                l3_pass += 1

        a_hits = {a["id"]: round(apply_formula(cfg, a["text_norm"], a["raw_emb"],
                                               a["imp"], a["rec"]), 3)
                  for a in assoc_to_card.get(cid, [])}

        leaked = sorted({leak_words[w] for w in leak_words if w in blob})

        rows.append({
            "card_id": cid,
            "title": title,
            "nodes": f"{card.get('node_start')}-{card.get('node_end')}",
            "category": card.get("category") or "",
            "importance": card.get("importance", ""),
            "annotate_source": card.get("annotate_source") or "",
            "L1_facts": ",".join(l1_facts),
            "L1_kinds": ",".join(f"{fid}:{l1_kinds[fid]}" for fid in l1_facts),
            "L2_pass": f"{l2_pass}/{l2_total}" if l2_total else "",
            "L3_gate_pass_050": f"{l3_pass}/{len(l1_facts)}" if l1_facts else "",
            "L3_norms": ";".join(f"{fid}={l3_norms[fid]}" for fid in l1_facts),
            "A_norms": ";".join(f"{aid}={v}" for aid, v in a_hits.items()),
            "trap_leak": ",".join(leaked),
            "noise_hits_050": noise_by_card.get(cid, 0),
        })

    rows.sort(key=lambda r: (-len(r["L1_facts"].split(",")) if r["L1_facts"] else 0,
                             r["card_id"]))

    csv_path = os.path.join(OUT, "card_test_matrix.csv")
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    json.dump(rows, open(os.path.join(OUT, "card_test_matrix.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    with_facts = [r for r in rows if r["L1_facts"]]
    l2_ok = sum(1 for r in rows if r["L2_pass"].startswith("1/1") or
                (r["L2_pass"] and r["L2_pass"].split("/")[0] == r["L2_pass"].split("/")[1]))
    print(f"[matrix] 卡总数 {len(rows)}，含事实卡 {len(with_facts)}，L2 全过卡 {l2_ok}", flush=True)
    print(f"[matrix] -> {csv_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
