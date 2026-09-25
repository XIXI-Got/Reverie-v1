#!/usr/bin/env python3
"""评分权重敏感性扫参（emerge 通道，离线，不动生产代码）。

忠实复刻 CardSurfacing.matching_cards 的排序：
  _score_card 词分（含触发层卡侧格式/地点 token）+ 标签 35 地板 + Ctrl+F 深扫加成（top-20 find 卡）
把各项加成权重参数化，1-D 滑动 + 2-D 网格，测 recall@3 / 门控浮现@0.5 / 事实卡平均排名 / top3 噪声。
输出: test/output/t710/score_sweep.json + score_sweep.csv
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
from card_store import CardStore, LabelIndexStore  # noqa: E402
from card_surfacing import (  # noqa: E402
    CardSurfacing,
    _card_searchable,
    card_format_tokens,
    card_location_tokens,
)
from memory_match import (  # noqa: E402
    expand_keywords,
    keywords_for_search,
    normalize_person_refs,
    query_format_scan,
    resolve_surfacing_match_mode,
    text_matches_query,
)
from ref_resolver import extract_ref_mentions, normalize_ref_slug  # noqa: E402
from score_pipeline import l1_card_for  # noqa: E402

CORPUS = os.path.join(ROOT, "test", "data-t710", "corpus_710.json")
AQ_PATH = os.path.join(ROOT, "test", "assoc_queries.json")
OUT = os.path.join(ROOT, "test", "output", "t710")
GATE = 0.50

BASE = {"title_sub": 40, "title_word": 15, "body_word": 5, "body_cap": 30,
        "body_sub": 20, "find_base": 18, "find_hit": 3, "find_cap": 12,
        "label_floor": 35}
FIND_LIMIT = 20  # matching_cards: max(limit=20, keyword_find_max=12) → 20（回顾意图亦 20）


def norm_text(s, cfg):
    return normalize_person_refs(s, cfg).lower()


def build_features(cfg, queries, cards, label_docs, mode):
    feat = {}
    for pid, q, l1_id in queries:
        kws_base = [kw for kw in expand_keywords(keywords_for_search(q, mode, config=cfg), cfg) if len(kw) >= 2]
        q_norm = normalize_person_refs(q, cfg).lower()
        scan = query_format_scan(q, cfg)
        label_ids = set()
        for ld in label_docs:
            if text_matches_query(ld.get("name") or "", q, mode):
                label_ids.update(str(x) for x in (ld.get("card_ids") or []))
        per_card = {}
        for c in cards:
            cid = str(c.get("id") or "")
            if not cid:
                continue
            # 复刻 _score_card 的 kws：base + 触发层卡侧 token
            kws = list(kws_base)
            title_raw = (c.get("title") or "").strip()
            summary_raw = (c.get("summary") or "").strip()
            if scan["date"] or scan["time"] or scan["number"] or scan["location"]:
                extra = []
                if scan["date"] or scan["time"] or scan["number"]:
                    tt, tb = card_format_tokens(
                        title_raw, summary_raw,
                        date=bool(scan["date"] and not scan["date_lits"]),
                        time=bool(scan["time"] and not scan["time_lits"]),
                        number=bool(scan["number"] and not scan["number_lits"]),
                    )
                    extra += tt + tb
                if scan["location"]:
                    tt, tb = card_location_tokens(title_raw, summary_raw)
                    extra += tt + tb
                for tok in extra:
                    if tok and tok not in kws and len(tok) >= 2:
                        kws.append(tok)

            title = norm_text(title_raw, cfg)
            searchable = norm_text(_card_searchable(c), cfg)
            hay = norm_text("\n".join(str(p) for p in [
                c.get("title") or "", c.get("summary") or "",
                c.get("excerpt") or "", c.get("content") or "",
                *[str(x) for x in (c.get("topic_labels") or [])],
                *[str(x) for x in (c.get("aliases") or [])],
            ] if p), cfg)
            tw = sum(1 for kw in kws if kw in title)
            bw = sum(1 for kw in kws if kw in searchable)
            fh = sum(1 for kw in kws_base if kw in hay)
            ref = c.get("ref")
            ref_hit = bool(ref) and any(normalize_ref_slug(m) == normalize_ref_slug(str(ref))
                                        for m in extract_ref_mentions(q))
            per_card[cid] = {
                "title_sub": q_norm in title and len(q_norm) >= 2,
                "title_word": tw, "body_word": bw,
                "body_sub": q_norm in searchable and len(q_norm) >= 2,
                "ref": ref_hit, "find_hits": fh,
                "label": cid in label_ids,
                "span": int(c.get("node_end") or 0) - int(c.get("node_start") or 0),
                "torder": int(c.get("timeline_order") or 0),
            }
        # find 加成只作用于 top-FIND_LIMIT 的深扫卡（复刻 keyword_find_cards 的截断）
        find_sorted = sorted(
            ((cid, f["find_hits"]) for cid, f in per_card.items() if f["find_hits"] > 0),
            key=lambda kv: -kv[1],
        )[:FIND_LIMIT]
        for cid, _ in find_sorted:
            per_card[cid]["find_active"] = True
        feat[pid] = {"l1_id": l1_id, "cards": per_card}
    return feat


def final_score(f, P):
    s = 0
    if f["title_sub"]:
        s += P["title_sub"]
    s += f["title_word"] * P["title_word"]
    s += min(f["body_word"] * P["body_word"], P["body_cap"])
    if f["body_sub"]:
        s += P["body_sub"]
    if f["ref"]:
        s += 80
    if f["label"]:
        s = max(s, P["label_floor"])
    if f.get("find_active"):
        boost = P["find_base"] + min(P["find_cap"], f["find_hits"] * P["find_hit"])
        if s > 0:
            s = s + (min(10, boost // 2) if boost > s else 0)
        else:
            s = boost
    return s


def metrics(feat, P):
    rows = []
    for pid, q in feat.items():
        l1_id = q["l1_id"]
        scored = sorted(q["cards"].items(),
                        key=lambda kv: (-final_score(kv[1], P), kv[1]["span"], kv[1]["torder"]))
        rank, norm = None, 0.0
        for i, (cid, f) in enumerate(scored, 1):
            if cid == l1_id:
                rank = i
                norm = min(1.0, final_score(f, P) / 100.0)
                break
        top3 = scored[:3]
        noise = sum(1 for cid, f in top3 if cid != l1_id and min(1.0, final_score(f, P) / 100.0) >= GATE)
        rows.append({"pid": pid, "rank": rank if rank else 21, "norm": norm, "in3": bool(rank and rank <= 3), "noise": noise})
    b_test = [r for r in rows if r["pid"].startswith("F")]
    return {"recall_at3": sum(1 for r in b_test if r["in3"]),
            "gate_050": sum(1 for r in b_test if r["norm"] >= GATE),
            "mean_rank": round(sum(r["rank"] for r in b_test) / len(b_test), 2),
            "noise_avg": round(sum(r["noise"] for r in rows) / max(len(rows), 1), 2),
            "n": len(b_test)}


def main() -> int:
    cfg = load_config()
    mode = resolve_surfacing_match_mode(cfg)
    store = CardStore(cfg)
    labels = LabelIndexStore(cfg)
    sf = CardSurfacing(cfg)
    corpus = json.load(open(CORPUS, encoding="utf-8"))
    conv = corpus["conversation"]
    facts = corpus["facts"] + corpus["control_facts"]
    aq = json.load(open(AQ_PATH, encoding="utf-8"))
    # 与 matching_cards 一致：只考虑可检索（done + scope/project 允许）的卡
    cards = [c for c in store.list_all() if sf._card_retrievable(c)]
    facts_by_id = {f["fact_id"]: f for f in facts}

    queries = []
    for f in facts:
        l1, _ = l1_card_for(f, conv, cards)
        queries.append((f["fact_id"], f["query_template"], str((l1 or {}).get("id") or "")))
    for a in aq.get("queries") or []:
        l1, _ = l1_card_for(facts_by_id[a["fact_id"]], conv, cards)
        queries.append((a["id"], a["text"], str((l1 or {}).get("id") or "")))

    feat = build_features(cfg, queries, cards, labels.list_all(), mode)
    base = metrics(feat, BASE)
    print("基线:", base, flush=True)

    sweeps = [
        ("title_word", [10, 15, 20, 25, 30]),
        ("body_word", [3, 5, 7, 10]),
        ("body_cap", [20, 30, 40]),
        ("body_sub", [0, 10, 20, 30]),
        ("title_sub", [30, 40, 50, 60]),
        ("find_base", [0, 10, 18, 25]),
        ("find_hit", [2, 3, 4]),
        ("find_cap", [8, 12, 20]),
        ("label_floor", [20, 35, 50]),
    ]
    sens = []
    for param, vals in sweeps:
        for v in vals:
            P = dict(BASE)
            P[param] = v
            m = metrics(feat, P)
            sens.append({"param": param, "value": v, **m})

    grid = []
    for fb in [0, 10, 18, 25]:
        for tw in [10, 15, 20, 25]:
            P = dict(BASE)
            P["find_base"] = fb
            P["title_word"] = tw
            grid.append({"find_base": fb, "title_word": tw, **metrics(feat, P)})
    best = max(grid, key=lambda r: (r["recall_at3"], -r["noise_avg"], r["gate_050"]))

    json.dump({"baseline": base, "sensitivity": sens, "grid": grid, "best": best},
              open(os.path.join(OUT, "score_sweep.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, "score_sweep.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["param", "value", "recall_at3", "gate_050", "mean_rank", "noise_avg"])
        w.writeheader()
        for r in sens:
            w.writerow(r)

    print("\n== 1-D 敏感性（recall@3 / gate@0.5 / 平均排名 / 噪声）==", flush=True)
    for r in sens:
        print(f"  {r['param']}={r['value']:<3} rec3={r['recall_at3']:<3} gate={r['gate_050']:<3} "
              f"meanrank={r['mean_rank']:<6} noise={r['noise_avg']}", flush=True)
    print(f"\n== 2-D 网格最优 == {best}", flush=True)
    print(f"-> {OUT}/score_sweep.json + score_sweep.csv", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
