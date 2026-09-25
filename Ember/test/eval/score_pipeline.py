#!/usr/bin/env python3
"""共享评分管线（优化方向 ②③④ 测量）：
- raw_* 函数产出「原始分量」（text_norm / raw 余弦 / importance / recency），不落参数
- apply_formula* 用参数把分量合成最终 norm，与生产 search_cards_hybrid 同构：
    norm = clamp01( max(text_norm, calibrate(raw_emb)) + w_imp*(imp-0.5) + w_rec*(rec-0.5) )
供 gate_scan.py / gate_scan_assoc.py / cal_scan.py 复用，保证测量=生产。
"""
import asyncio
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_store import CardStore  # noqa: E402
from card_surfacing import (  # noqa: E402
    CardSurfacing,
    _score_card,
    calibrate_embedding_sim,
    card_boost_factors,
    card_importance_norm,
    card_recency_norm,
)
from ember_embedding import EmberEmbeddingStore  # noqa: E402

CORPUS = os.path.join(ROOT, "test", "data-t710", "corpus_710.json")
AQ_PATH = os.path.join(ROOT, "test", "assoc_queries.json")
OUT = os.path.join(ROOT, "test", "output", "t710")


def _norm_text(t: str) -> str:
    """数字两侧空格归一化 + 小写，与检索侧 memory_match 一致。"""
    t = re.sub(r"(?<=\d)\s+", "", t or "")
    t = re.sub(r"\s+(?=\d)", "", t)
    return t.lower()


def keyword_groups(fact: dict) -> list:
    """把 expected_keywords 归一化成「同义词组」。

    每个元素：str（单值，须命中）或 list[str]（同义组，命中任意一个即算该组命中）。
    向后兼容：平铺字符串列表仍当作多个独立单值组。
    """
    groups = []
    for item in fact.get("expected_keywords") or []:
        if isinstance(item, (list, tuple)):
            groups.append([_norm_text(str(x)) for x in item if str(x).strip()])
        else:
            groups.append(_norm_text(str(item)))
    return groups


def group_hit(groups: list, text: str) -> int:
    """命中组数：组内任意词命中即算该组命中。"""
    t = _norm_text(text)
    hit = 0
    for g in groups:
        if isinstance(g, list):
            if any(x in t for x in g):
                hit += 1
        else:
            if g in t:
                hit += 1
    return hit


def l1_card_for(fact, conv, cards):
    """L1 卡：正文含注入轮 user 文本（精确）或 ≥50% 关键词组（弱）。"""
    groups = keyword_groups(fact)
    inj = fact.get("injected_at_turns") or []
    if isinstance(inj, (int, float)):
        inj = [int(inj)]
    src_texts = []
    for tn in inj:
        for row in conv:
            if row["turn"] == int(tn) and row.get("role") == "user":
                src_texts.append(str(row.get("text") or ""))
    best = None
    for c in cards:
        blob = (str(c.get("content") or "") + " " + str(c.get("excerpt") or "")).lower()
        for st in src_texts:
            if st and st.lower() in blob:
                return c, "exact"
        hit = group_hit(groups, blob)
        if groups and hit >= max(1, len(groups) // 2) and best is None:
            best = c
    return best, ("weak" if best else None)


def _card_vec_text(card) -> str:
    return f"{card.get('title') or ''}\n{card.get('summary') or ''}\n{', '.join(card.get('topic_labels') or [])}"


async def _cosine_for(emb, q_text: str, card) -> float:
    try:
        qv = await emb._generate_embedding(q_text)
        cv = await emb._generate_embedding(_card_vec_text(card))
        return float(emb.cosine_similarity(qv, cv))
    except Exception:
        return 0.0


def _row_components(cfg, card, text_norm: float, raw_emb: float, q_text: str = "") -> dict:
    return {
        "text_norm": round(min(1.0, text_norm), 4),
        "raw_emb": round(raw_emb, 4),
        "imp": round(card_importance_norm(card), 4) if card else 0.5,
        "rec": round(card_recency_norm(card, cfg), 4) if card else 0.5,
        "l1_card": (card or {}).get("id"),
        "query": q_text,
    }


async def raw_fact_rows(cfg, emb, facts, conv, cards) -> list[dict]:
    rows = []
    for fact in facts:
        l1, kind = l1_card_for(fact, conv, cards)
        q = fact["query_template"]
        text_norm = _score_card(l1, q, cfg) / 100.0 if l1 else 0.0
        raw_emb = 0.0
        if l1 and emb.enabled:
            raw_emb = await _cosine_for(emb, q, l1)
        row = _row_components(cfg, l1, text_norm, raw_emb, q)
        row.update({"fact_id": fact["fact_id"], "group": fact.get("group", "test"),
                    "l1_kind": kind})
        rows.append(row)
    return rows


async def raw_assoc_rows(cfg, emb, aq, facts, conv, cards) -> list[dict]:
    rows = []
    for q in aq.get("queries") or []:
        fact = facts[q["fact_id"]]
        l1, kind = l1_card_for(fact, conv, cards)
        text_norm = _score_card(l1, q["text"], cfg) / 100.0 if l1 else 0.0
        raw_emb = 0.0
        if l1 and emb.enabled:
            raw_emb = await _cosine_for(emb, q["text"], l1)
        row = _row_components(cfg, l1, text_norm, raw_emb, q["text"])
        row.update({"id": q["id"], "fact_id": q["fact_id"], "l1_kind": kind,
                    "text": q["text"]})
        rows.append(row)
    return rows


async def raw_noise_candidates(cfg, emb, queries: list[str], limit: int = 20) -> dict:
    """每条样本查询 → 候选卡分量列表（生产 search_cards_hybrid 的并集：
    matching_cards 文本命中 ∪ 向量 top-K），原始分量供离线扫描合成。"""
    surfacing = CardSurfacing(cfg)
    out = {}
    for q in queries:
        by_id: dict[str, dict] = {}
        for text_score, card in surfacing.matching_cards(q, limit=limit):
            cid = str(card.get("id") or "")
            if not cid:
                continue
            by_id[cid] = _row_components(cfg, card, float(text_score) / 100.0, 0.0, q)
        if emb.enabled:
            try:
                for item_id, _itype, sim in await emb.search_by_text(q, top_k=limit, item_type="card"):
                    cid = str(item_id)
                    card = surfacing.cards.get(cid)
                    if not card:
                        continue
                    if cid in by_id:
                        by_id[cid]["raw_emb"] = round(max(by_id[cid]["raw_emb"], float(sim)), 4)
                    else:
                        by_id[cid] = _row_components(cfg, card, 0.0, float(sim), q)
            except Exception:
                pass
        out[q] = list(by_id.values())
    return out


def apply_formula_params(text_norm: float, raw_emb: float, imp: float, rec: float,
                         cal_low: float, cal_high: float,
                         w_imp: float, w_rec: float) -> float:
    """离线合成：与生产同构的最终 norm（不读 config，参数显式传入）。"""
    if cal_high <= cal_low:
        cal_high = cal_low + 1e-6
    emb_cal = min(1.0, max(0.0, (float(raw_emb) - cal_low) / (cal_high - cal_low)))
    base = max(float(text_norm), emb_cal)
    f = w_imp * (float(imp) - 0.5) + w_rec * (float(rec) - 0.5)
    return min(1.0, max(0.0, base + f))


def apply_formula(cfg, text_norm: float, raw_emb: float, imp: float, rec: float) -> float:
    """当前 config 参数下的合成 norm（用于默认扫描表）。"""
    sf = (cfg or {}).get("surfacing", {}) or {}
    return apply_formula_params(
        text_norm, raw_emb, imp, rec,
        float(sf.get("emb_cal_low", 0.15)), float(sf.get("emb_cal_high", 0.65)),
        float(sf.get("score_importance_weight", 0.0)), float(sf.get("score_recency_weight", 0.0)),
    )


def scan_table(fact_rows, gates, cfg) -> list[dict]:
    """按当前 config 公式做门控扫描（test 组 + control 组）。"""
    scan = []
    for g in gates:
        test_pass = sum(1 for r in fact_rows if r["group"] == "test"
                        and apply_formula(cfg, r["text_norm"], r["raw_emb"], r["imp"], r["rec"]) >= g)
        test_total = sum(1 for r in fact_rows if r["group"] == "test")
        ctrl_pass = sum(1 for r in fact_rows if r["group"] != "test"
                        and apply_formula(cfg, r["text_norm"], r["raw_emb"], r["imp"], r["rec"]) >= g)
        scan.append({"gate": g, "test_surfaced": test_pass, "test_total": test_total,
                     "ctrl_surfaced": ctrl_pass, "ctrl_total": len(fact_rows) - test_total,
                     "test_rate": round(test_pass / max(test_total, 1), 4)})
    return scan


def noise_avg(noise_candidates, gate: float, cal_low: float, cal_high: float,
              w_imp: float, w_rec: float) -> dict:
    """每查询候选（生产 top-20 并集）中合成 norm ≥ 门控 的无关卡数均值。"""
    per_query = []
    for q, cands in noise_candidates.items():
        n = sum(1 for c in cands
                if apply_formula_params(c["text_norm"], c["raw_emb"], c["imp"], c["rec"],
                                        cal_low, cal_high, w_imp, w_rec) >= gate)
        per_query.append(n)
    return {"avg": round(sum(per_query) / max(len(per_query), 1), 2),
            "per_query": per_query, "queries": list(noise_candidates.keys())}


async def load_all():
    cfg = load_config()
    emb = EmberEmbeddingStore(cfg)
    corpus = json.load(open(CORPUS, encoding="utf-8"))
    conv = corpus["conversation"]
    facts = corpus["facts"] + corpus["control_facts"]
    aq = json.load(open(AQ_PATH, encoding="utf-8"))
    cards = CardStore(cfg).list_all()
    return cfg, emb, conv, facts, aq, cards
