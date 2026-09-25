#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Score qa.json against Ember retrieval (CardSurfacing / search_cards_hybrid).

Uses the isolated lab store. Cutoff = only cards whose node_end is before the
question point (what would exist if the year were lived up to that turn).

A retrieved window is the concatenated original card bodies. Scoring is the
same mixed standard as qa_score: combined = 0.5 * turn + 0.5 * keyword.

Usage:
  python test/eval/run_ember_recall_eval.py
  python test/eval/run_ember_recall_eval.py --inject --force
  python test/eval/run_ember_recall_eval.py --embed --k 3,5,10,20
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys
from collections import defaultdict

EVAL_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.dirname(EVAL_DIR)
ROOT = os.path.dirname(TEST_DIR)
sys.path.insert(0, TEST_DIR)
from _paths import DATA_DIR, OUTPUT_DIR  # noqa: E402

for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
sys.path.insert(0, ROOT)
sys.path.insert(0, EVAL_DIR)

from lab_store import default_lab_dir, ensure_lab_dir, lab_status  # noqa: E402
from qa_score import compact, score_window  # noqa: E402

QA_PATH = os.path.join(DATA_DIR, "qa.json")
INJECT_OUT = os.path.join(OUTPUT_DIR, "corpus_qa", "inject.json")
TOPIC_INJECT = os.path.join(OUTPUT_DIR, "corpus_qa", "topic_inject.json")
TOPIC_V2_INJECT = os.path.join(OUTPUT_DIR, "corpus_qa", "topic_inject_v2.json")
OUT_DIR = os.path.join(OUTPUT_DIR, "corpus_qa")
DEFAULT_KS = (1, 3, 5, 10, 20)
WINDOW_BINS = (("near", 0, 30000), ("mid", 30000, 80000), ("far", 80000, 10**9))


def _setup_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
            return
        except Exception:
            pass
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


def _bind_lab(store: str | None = None) -> str:
    lab = os.path.abspath(store) if store else default_lab_dir()
    ensure_lab_dir(lab)
    os.environ["REVERIE_BUCKETS_DIR"] = lab
    os.environ["EMBER_LAB_STORE"] = "1"
    return lab


def _guess_inject(lab: str) -> str:
    name = os.path.basename(os.path.abspath(lab))
    if name == "data-memory-topic-v2":
        return TOPIC_V2_INJECT
    if name == "data-memory-topic":
        return TOPIC_INJECT
    if name.startswith("data-memory-topic-"):
        suffix = name[len("data-memory-topic-"):]
        return os.path.join(OUT_DIR, f"topic_inject_{suffix}.json")
    return INJECT_OUT


def window_bin(n: int | None) -> str:
    if n is None:
        return "unknown"
    for name, lo, hi in WINDOW_BINS:
        if lo <= n < hi:
            return name
    return "unknown"


def card_body(card: dict) -> str:
    body = str(card.get("content") or card.get("excerpt") or "").strip()
    extra = []
    title = str(card.get("title") or "").strip()
    summary = str(card.get("summary") or "").strip()
    if title:
        extra.append(title)
    if summary and summary not in body:
        extra.append(summary)
    if extra:
        return "\n".join(extra) + ("\n" + body if body else "")
    return body


def mean(xs: list[float]) -> float:
    return round(sum(xs) / len(xs), 4) if xs else 0.0


def agg(vals: list[float]) -> dict:
    return {
        "n": len(vals),
        "mean": mean(vals),
        "full": sum(1 for v in vals if v >= 0.999),
        "full_pct": round(sum(1 for v in vals if v >= 0.999) / len(vals), 4) if vals else 0,
        "ge50": sum(1 for v in vals if v >= 0.5),
        "ge50_pct": round(sum(1 for v in vals if v >= 0.5) / len(vals), 4) if vals else 0,
    }


def load_inject(path: str | None = None) -> dict:
    p = path or INJECT_OUT
    if not os.path.isfile(p):
        return {}
    return json.load(open(p, encoding="utf-8"))


def node_index(mapping: dict[str, int], q: dict) -> int | None:
    tid = str(q.get("question_turn_id") or "")
    if tid and tid in mapping:
        return int(mapping[tid])
    return None


def reverse_nodes(mapping: dict[str, int]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = defaultdict(list)
    for tid, node in mapping.items():
        if tid == "TEST-BANNER":
            continue
        out[int(node)].append(tid)
    return out


def turn_ids_in_cards(cards: list[dict], node_to_tids: dict[int, list[str]]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for card in cards:
        lo = int(card.get("node_start") or 0)
        hi = int(card.get("node_end") or 0)
        for n in range(lo, hi + 1):
            for tid in node_to_tids.get(n, []):
                if tid not in seen:
                    seen.add(tid)
                    out.append(tid)
    return out


def l1_covered(quotes: list[str], cards: list[dict]) -> list[bool]:
    blob = compact("\n".join(card_body(c) for c in cards))
    flags = []
    for quote in quotes:
        cq = compact(quote)
        flags.append(bool(cq) and cq in blob)
    return flags


async def maybe_inject(*, force: bool, inject_path: str | None = None) -> dict:
    st = lab_status(default_lab_dir())
    has_cards = int(st.get("card_count") or 0) > 0
    has_map = bool(load_inject(inject_path).get("turn_id_to_node"))
    if has_cards and has_map and not force:
        print(f"[eval] reuse lab: {st['card_count']} cards", flush=True)
        return load_inject(inject_path)
    from inject_corpus import inject
    print("[eval] injecting corpus into lab store…", flush=True)
    return await inject(force=True)


async def retrieve(
    query: str,
    *,
    cfg: dict,
    pool: list[dict],
    limit: int,
    embed: bool,
) -> list[tuple[float, dict]]:
    from card_surfacing import CardSurfacing, search_cards_hybrid

    if embed:
        from ember_embedding import EmberEmbeddingStore
        emb = EmberEmbeddingStore(cfg)
        hits = await search_cards_hybrid(
            query, cfg, ember_embedding=emb, limit=limit, pool=pool,
        )
        by_id = {str(c.get("id")): c for c in pool}
        out = []
        for h in hits:
            card = by_id.get(str(h.get("id") or ""))
            if card:
                out.append((float(h.get("score") or 0), card))
        return out
    sf = CardSurfacing(cfg)
    ranked = sf.matching_cards(query, limit=limit, pool=pool)
    return [(float(s), c) for s, c in ranked]


async def evaluate(
    *,
    ks: tuple[int, ...],
    embed: bool,
    inject_meta: dict | None = None,
) -> dict:
    from utils import load_config
    from card_store import CardStore

    qa = json.load(open(QA_PATH, encoding="utf-8"))
    questions = qa.get("questions") or []
    inject_meta = inject_meta if inject_meta is not None else load_inject()
    mapping: dict[str, int] = {}
    for k, v in (inject_meta.get("turn_id_to_node") or {}).items():
        if k == "TEST-BANNER":
            continue
        try:
            mapping[str(k)] = int(v)
        except (TypeError, ValueError):
            continue
    node_to_tids = reverse_nodes(mapping)
    cfg = load_config()
    all_cards = CardStore(cfg).list_all()
    max_k = max(ks)

    rows = []
    for q in questions:
        q_node = node_index(mapping, q)
        pool = all_cards
        if q_node is not None:
            pool = [c for c in all_cards if int(c.get("node_end") or 0) < q_node]
        # 月份/时间范围索引已移入检索函数 search_cards_hybrid / _search_pool，
        # 由 surfacing.time_index_enabled 开关控制；harness 不再重复预过滤。
        quotes = [e.get("quote") or "" for e in q.get("evidence") or []]
        gold_tids = [e.get("turn_id") for e in q.get("evidence") or [] if e.get("turn_id")]
        kw = q.get("keywords") or []
        sent = q.get("sentences") or []
        l1 = l1_covered(quotes, pool)
        ranked = await retrieve(
            q.get("question") or "",
            cfg=cfg,
            pool=pool,
            limit=max_k,
            embed=embed,
        )
        is_temporal = (q.get("category") or "") == "temporal"
        scores_by_k = {}
        for k in ks:
            top = [c for _s, c in ranked[:k]]
            text = "\n".join(card_body(c) for c in top)
            # T6：非时序题 turn 召回改为 quote 精确匹配（内容真正被捞到），
            # 消除切片 overlap 导致的 node 范围假召回；时序题保留 turn_id
            # （月份判定依赖 turn_id 时间戳）。
            rec_tids = turn_ids_in_cards(top, node_to_tids) if is_temporal else None
            sc = score_window(
                text,
                keywords=kw,
                sentences=sent,
                gold_quotes=quotes,
                gold_turn_ids=gold_tids,
                recalled_turn_ids=rec_tids,
                category=q.get("category"),
                optional_keywords=q.get("optional_keywords") or [],
            )
            scores_by_k[str(k)] = sc
        rows.append({
            "qa_id": q["qa_id"],
            "category": q.get("category"),
            "window_chars": q.get("window_chars"),
            "window_bin": window_bin(q.get("window_chars")),
            "question_node": q_node,
            "visible_cards": len(pool),
            "retrieved": [
                {
                    "id": c.get("id"),
                    "score": s,
                    "title": (c.get("title") or "")[:80],
                    "node_start": c.get("node_start"),
                    "node_end": c.get("node_end"),
                }
                for s, c in ranked[:max_k]
            ],
            "l1_hits": sum(l1),
            "l1_total": len(l1),
            "l1_all": bool(l1) and all(l1),
            "scores_by_k": scores_by_k,
        })
    return {
        "retriever": "search_cards_hybrid" if embed else "CardSurfacing.matching_cards",
        "store": cfg.get("buckets_dir"),
        "card_count": len(all_cards),
        "ks": list(ks),
        "scoring": qa.get("scoring"),
        "rows": rows,
    }


def pack_summary(payload: dict, *, auto_rows: list[dict] | None = None) -> dict:
    all_rows = payload["rows"]
    rows = auto_rows if auto_rows is not None else all_rows
    auto_ids = {r["qa_id"] for r in rows}
    held = [r for r in all_rows if r["qa_id"] not in auto_ids]
    ks = [str(k) for k in payload["ks"]]
    by_k = {}
    for k in ks:
        by_k[k] = {
            "combined": agg([r["scores_by_k"][k]["combined"] for r in rows]),
            "turn": agg([r["scores_by_k"][k]["turn_score"] for r in rows]),
            "keyword": agg([r["scores_by_k"][k]["keyword_score"] for r in rows]),
            "by_category": {},
            "by_window": {},
        }
        cats = sorted({r["category"] for r in rows})
        for cat in cats:
            sub = [r for r in rows if r["category"] == cat]
            by_k[k]["by_category"][cat] = {
                "n": len(sub),
                "combined": mean([r["scores_by_k"][k]["combined"] for r in sub]),
                "turn": mean([r["scores_by_k"][k]["turn_score"] for r in sub]),
                "keyword": mean([r["scores_by_k"][k]["keyword_score"] for r in sub]),
            }
        for name, _lo, _hi in WINDOW_BINS:
            sub = [r for r in rows if r["window_bin"] == name]
            by_k[k]["by_window"][name] = {
                "n": len(sub),
                "combined": mean([r["scores_by_k"][k]["combined"] for r in sub]),
            }
    l1_all = sum(1 for r in rows if r["l1_all"])
    k_rep = "3" if "3" in ks else ks[0]
    lows = []
    for r in rows:
        sc = r["scores_by_k"][k_rep]
        if sc["combined"] < 0.5:
            lows.append({
                "qa_id": r["qa_id"],
                "category": r["category"],
                "window_bin": r["window_bin"],
                "combined": sc["combined"],
                "turn": sc["turn_score"],
                "keyword": sc["keyword_score"],
                "l1_all": r["l1_all"],
            })
    assoc = {
        "n": len(held),
        "by_k": {},
        "passed_at_k3": [],
        "failed_at_k3": [],
    }
    for k in ks:
        passed_ids = []
        kw_hits = 0
        kw_total = 0
        for r in held:
            sc = r["scores_by_k"][k]
            kw_hits += int(sc.get("keyword_hits") or 0)
            kw_total += int(sc.get("keyword_total") or 0)
            if float(sc.get("keyword_score") or 0) >= 0.999:
                passed_ids.append(r["qa_id"])
        assoc["by_k"][k] = {
            "passed": len(passed_ids),
            "n": len(held),
            "passed_pct": round(len(passed_ids) / len(held), 4) if held else 0,
            "keyword_hits": kw_hits,
            "keyword_total": kw_total,
            "passed_ids": passed_ids,
        }
    if "3" in assoc["by_k"]:
        passed3 = set(assoc["by_k"]["3"]["passed_ids"])
        assoc["passed_at_k3"] = sorted(passed3)
        assoc["failed_at_k3"] = sorted(r["qa_id"] for r in held if r["qa_id"] not in passed3)

    return {
        "retriever": payload["retriever"],
        "store": payload["store"],
        "card_count": payload["card_count"],
        "n": len(rows),
        "n_all": len(all_rows),
        "held_out": [r["qa_id"] for r in held],
        "held_out_category": "association" if held else "",
        "association": assoc,
        "l1_all": l1_all,
        "l1_all_pct": round(l1_all / len(rows), 4) if rows else 0,
        "by_k": by_k,
        "below_0.5_at_k3": lows,
    }


def write_report(summary: dict, ks: tuple[int, ...], *, path: str | None = None) -> str:
    k3 = "3" if "3" in summary["by_k"] else str(ks[0])
    s3 = summary["by_k"][k3]
    lines = [
        "# Ember 检索评测（沈砚语料）",
        "",
        f"检索器：`{summary['retriever']}`",
        f"记忆库：`{summary['store']}` · 卡片 {summary['card_count']} · 自动评分 {summary['n']} 题"
        + (f"（联想 {len(summary.get('held_out') or [])} 题改手动，不进总分）" if summary.get("held_out") else ""),
        "cutoff：只搜 `node_end` 早于提问点的卡。",
        "窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。",
        f"L1 切片覆盖（金标原文在提问前可见卡里）：**{summary['l1_all']}/{summary['n']} ({summary['l1_all_pct']:.1%})**",
        "",
        "## top-k",
        "",
        "| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for k in ks:
        a = summary["by_k"][str(k)]
        lines.append(
            f"| {k} | {a['combined']['mean']:.1%} | {a['turn']['mean']:.1%} | "
            f"{a['keyword']['mean']:.1%} | {a['combined']['full']}/{a['combined']['n']} | "
            f"{a['combined']['ge50']}/{a['combined']['n']} |"
        )
    lines += [
        "",
        f"## 题型 @k={k3}",
        "",
        "| 题型 | n | combined | 轮次 | 词组 |",
        "|---|---:|---:|---:|---:|",
    ]
    for cat, a in s3["by_category"].items():
        lines.append(
            f"| {cat} | {a['n']} | {a['combined']:.1%} | {a['turn']:.1%} | {a['keyword']:.1%} |"
        )
    labels = {"near": "<30k", "mid": "30k–80k", "far": ">80k"}
    lines += [
        "",
        f"## 距离 @k={k3}",
        "",
        "| 分层 | n | combined |",
        "|---|---:|---:|",
    ]
    for name, a in s3["by_window"].items():
        lines.append(f"| {name} {labels.get(name, '')} | {a['n']} | {a['combined']:.1%} |")
    assoc = summary.get("association") or {}
    if summary.get("held_out"):
        lines += [
            "",
            "## 联想（全词命中才算通过，不进总分）",
            "",
            f"Q106–Q125 共 {len(summary['held_out'])} 题。必中词组全部命中才算通过；可选组不挡。",
            "",
            "| k | 通过 | 词组命中 |",
            "|---:|---:|---:|",
        ]
        for k in ks:
            a = (assoc.get("by_k") or {}).get(str(k)) or {}
            n = int(a.get("n") or 0)
            p = int(a.get("passed") or 0)
            hits = int(a.get("keyword_hits") or 0)
            total = int(a.get("keyword_total") or 0)
            pct = a.get("passed_pct") or 0
            lines.append(f"| {k} | {p}/{n} ({pct:.1%}) | {hits}/{total} |")
        if assoc.get("passed_at_k3") or assoc.get("failed_at_k3"):
            lines += [
                "",
                f"@k=3 通过：{' '.join(assoc.get('passed_at_k3') or []) or '（无）'}",
                f"@k=3 未过：{' '.join(assoc.get('failed_at_k3') or []) or '（无）'}",
            ]
    lows = summary.get("below_0.5_at_k3") or []
    if lows:
        lines += ["", f"### combined < 0.5 @k=3（{len(lows)}）", ""]
        for m in lows[:50]:
            lines.append(
                f"- `{m['qa_id']}` [{m['category']}/{m['window_bin']}] "
                f"turn={m['turn']:.2f} kw={m['keyword']:.2f} comb={m['combined']:.2f}"
                f"{'' if m['l1_all'] else ' · L1 未覆盖'}"
            )
    os.makedirs(OUT_DIR, exist_ok=True)
    path = path or os.path.join(OUT_DIR, "ember_recall.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


async def async_main(args: argparse.Namespace) -> int:
    lab = _bind_lab(args.store)
    inject_path = args.inject_json or (_guess_inject(lab) if args.store else INJECT_OUT)
    if args.store:
        inject_meta = load_inject(inject_path)
        print(f"[eval] store={lab} mapping={inject_path}", flush=True)
    else:
        inject_meta = await maybe_inject(force=bool(args.force), inject_path=inject_path)
    if not inject_meta.get("turn_id_to_node"):
        print("[eval] inject mapping missing — pass --inject-json or run with --force", flush=True)
        return 2
    ks = tuple(int(x) for x in str(args.k).split(",") if x.strip())
    payload = await evaluate(ks=ks, embed=bool(args.embed), inject_meta=inject_meta)
    auto_rows = [r for r in payload["rows"] if r.get("category") != "association"]
    summary = pack_summary(payload, auto_rows=auto_rows)
    os.makedirs(OUT_DIR, exist_ok=True)
    out_name = str(args.out_name or "ember_recall").strip() or "ember_recall"
    json_path = os.path.join(OUT_DIR, f"{out_name}.json")
    md_path = os.path.join(OUT_DIR, f"{out_name}.md")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "rows": payload["rows"]}, f, ensure_ascii=False, indent=2)
        f.write("\n")
    path = write_report(summary, ks, path=md_path)
    print(f"wrote {path}", flush=True)
    k3 = "3" if "3" in summary["by_k"] else str(ks[0])
    a = summary["by_k"][k3]
    print(
        f"Ember @{k3}  combined={a['combined']['mean']:.1%}  "
        f"turn={a['turn']['mean']:.1%}  kw={a['keyword']['mean']:.1%}  "
        f"L1={summary['l1_all']}/{summary['n']}",
        flush=True,
    )
    for k in ks:
        b = summary["by_k"][str(k)]
        print(
            f"  @{k:<3} combined={b['combined']['mean']:.1%}  "
            f"turn={b['turn']['mean']:.1%}  kw={b['keyword']['mean']:.1%}",
            flush=True,
        )
    return 0


def main() -> int:
    _setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--inject", action="store_true", help="inject if lab is empty")
    ap.add_argument("--force", action="store_true", help="re-inject even if lab has cards")
    ap.add_argument("--embed", action="store_true", help="use search_cards_hybrid (+ vectors)")
    ap.add_argument("--k", default="1,3,5,10,20")
    ap.add_argument("--store", default="", help="lab buckets dir (skip live inject)")
    ap.add_argument("--inject-json", default="", help="turn_id_to_node mapping json")
    ap.add_argument("--out-name", default="ember_recall", help="output basename under output/corpus_qa/")
    args = ap.parse_args()
    args.store = args.store.strip() or None
    args.inject_json = args.inject_json.strip() or None
    if args.force:
        args.inject = True
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
