#!/usr/bin/env python3
"""评分点明细表 v3（emerge 通道口径，2026-08-16 用户定稿）：
一行 = 一个评分点（80 条 B 类事实查询 + 10 条 A 类联想查询）。
排序 = emerge 通道 matching_cards 的文本分排序（用户口径：召回只认 top-3）。
列：
  评分点 | 查询 | 类型 |
  最高卡id+分 | 最高卡命中词计算 | 最高卡=事实卡 |
  事实卡id+分 | 事实卡命中词计算 | 事实卡排名 | 事实卡在top3 | 事实卡浮现(文本分≥0.50) |
  噪声卡1~3（top-3 中非事实卡且文本分≥0.50：id+分+命中词）| 噪声合计
- 分数 = 文本分 text_norm = _score_card/100（emerge 不使用向量）
- 命中词计算 = 与 _score_card 同构：标题/摘要/正文/标签分列 + 子串/ref 加分
输出: test/output/t710/query_score_table.csv + .json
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
from card_surfacing import (  # noqa: E402
    CardSurfacing,
    _card_searchable,
    _score_card,
)
from memory_match import expand_keywords, keywords_for_search, normalize_person_refs  # noqa: E402
from score_pipeline import OUT, l1_card_for  # noqa: E402

CORPUS = os.path.join(ROOT, "test", "data-t710", "corpus_710.json")
AQ_PATH = os.path.join(ROOT, "test", "assoc_queries.json")
GATE = 0.50


def hit_calc(card, q, cfg, kws) -> str:
    """与 _score_card 同构的命中词计算字符串（按字段拆分）。
    文本得分结构（_score_card v2.1）：标题整体子串 +40 / 标题词 +15/词 /
    正文词（摘要+正文+标签+别名 合并 haystack）+5/词封顶 30 / 正文整体子串 +20 / ref +80。
    """
    if card is None:
        return ""
    title = normalize_person_refs((card.get("title") or "").strip(), cfg)
    summary = normalize_person_refs((card.get("summary") or "").strip(), cfg)
    excerpt = normalize_person_refs((card.get("excerpt") or ""), cfg)
    qn = normalize_person_refs(q, cfg)
    labels = list(card.get("topic_labels") or [])
    aliases = list(card.get("aliases") or [])
    searchable = normalize_person_refs(_card_searchable(card), cfg).lower()
    tl = title.lower()
    parts = []
    if len(qn) >= 2 and qn.lower() in tl:
        parts.append("标题子串+40")
    tw = [kw for kw in kws if kw and len(kw) >= 2 and kw.lower() in tl]
    if tw:
        parts.append(f"标题词[{','.join(tw)}]+15×{len(tw)}")
    sm = [kw for kw in kws if kw and len(kw) >= 2 and kw.lower() in summary.lower()]
    if sm:
        parts.append(f"摘要词[{','.join(sm)}]")
    ex = [kw for kw in kws if kw and len(kw) >= 2 and kw.lower() in str(excerpt)[:1200].lower()]
    if ex:
        parts.append(f"正文词[{','.join(ex)}]")
    lb = [kw for kw in kws if kw and len(kw) >= 2
          and any(kw.lower() in str(l).lower() for l in labels + aliases)]
    if lb:
        parts.append(f"标签/别名词[{','.join(lb)}]")
    bw = [kw for kw in kws if kw and len(kw) >= 2 and kw.lower() in searchable]
    if bw:
        parts.append(f"（正文合并命中 {len(bw)} 词 → +{min(len(bw) * 5, 30)}）")
    if len(qn) >= 2 and qn.lower() in searchable:
        parts.append("正文子串+20")
    ref = card.get("ref")
    if ref:
        from ref_resolver import extract_ref_mentions, normalize_ref_slug
        slug = normalize_ref_slug(str(ref))
        if any(normalize_ref_slug(m) == slug for m in extract_ref_mentions(q)):
            parts.append("ref+80")
    text_score = _score_card(card, q, cfg)
    hit = "+".join(parts) if parts else "无文本命中"
    return f"{hit} → text={min(1.0, text_score / 100):.2f}"


def main() -> int:
    cfg = load_config()
    surfacing = CardSurfacing(cfg)
    corpus = json.load(open(CORPUS, encoding="utf-8"))
    conv = corpus["conversation"]
    facts = corpus["facts"] + corpus["control_facts"]
    aq = json.load(open(AQ_PATH, encoding="utf-8"))
    cards = surfacing.cards.list_all()
    facts_by_id = {f["fact_id"]: f for f in facts}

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
        kws = expand_keywords(keywords_for_search(q, "fuzzy", config=cfg), cfg)
        ranked = surfacing.matching_cards(q, limit=20)  # [(raw_text_score, card)]

        top = ranked[0] if ranked else None
        l1_rank = None
        l1_norm = None
        for i, (s, c) in enumerate(ranked, 1):
            if str(c.get("id") or "") == l1_id:
                l1_rank = i
                l1_norm = min(1.0, s / 100.0)
                break
        # 事实卡存在但没进 top-20 时：直接算它的文本分（不误标"无L1卡"）
        if l1_card and l1_norm is None:
            l1_norm = min(1.0, _score_card(l1_card, q, cfg) / 100.0)

        noise = []
        for s, c in ranked[:3]:
            cid = str(c.get("id") or "")
            n = min(1.0, s / 100.0)
            if cid != l1_id and n >= GATE:
                noise.append((cid, n, c))

        row = {
            "评分点": pid,
            "查询": q,
            "检索关键词": "、".join(kws),
            "类型": ptype,
            "最高卡": (f"{top[1].get('id')} 分={min(1.0, top[0] / 100.0):.3f}") if top else "",
            "最高卡命中": hit_calc(top[1], q, cfg, kws) if top else "",
            "最高卡=事实卡": "是" if (top and l1_id and str(top[1].get("id") or "") == l1_id) else "否",
            "事实卡": (f"{l1_id} 分={l1_norm:.3f}") if l1_card else "(无L1卡)",
            "事实卡命中": hit_calc(l1_card, q, cfg, kws) if l1_card else "",
            "事实卡排名": l1_rank if l1_rank else ">20",
            "事实卡在top3": "是" if (l1_rank is not None and l1_rank <= 3) else "否",
            "事实卡浮现≥0.50": "是" if (l1_norm is not None and l1_norm >= GATE) else "否",
        }
        for k in range(3):
            if k < len(noise):
                cid, n, c = noise[k]
                row[f"噪声卡{k + 1}"] = f"{cid} 分={n:.3f} 命中={hit_calc(c, q, cfg, kws)}"
            else:
                row[f"噪声卡{k + 1}"] = ""
        row["噪声合计"] = len(noise)
        rows.append(row)

    csv_path = os.path.join(OUT, "query_score_table_v6.csv")
    fields = ["评分点", "查询", "检索关键词", "类型", "最高卡", "最高卡命中", "最高卡=事实卡",
              "事实卡", "事实卡命中", "事实卡排名", "事实卡在top3", "事实卡浮现≥0.50",
              "噪声卡1", "噪声卡2", "噪声卡3", "噪声合计"]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    json.dump(rows, open(os.path.join(OUT, "query_score_table.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"[qst] DONE -> {csv_path}（{len(rows)} 个评分点，emerge 文本通道口径）", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
