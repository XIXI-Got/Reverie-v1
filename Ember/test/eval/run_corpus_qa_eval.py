#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Window-scoring eval for qa.json (NOT card-id recall).

A candidate text window is scored by keyword-group hit + gold-sentence hit.
See qa_score.py.

Modes:
  evidence  — concat cited quotes (oracle / gold-alignment check)
  recency   — last N chars of corpus before the question point
              (shows how much a dumb recency buffer covers)

Usage:
  python test/eval/run_corpus_qa_eval.py
  python test/eval/run_corpus_qa_eval.py --budgets 2000,4000,8000,16000
"""
from __future__ import annotations

import argparse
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

sys.path.insert(0, EVAL_DIR)

from qa_score import (  # noqa: E402
    evidence_window,
    recency_window,
    score_window,
)

QA_PATH = os.path.join(DATA_DIR, "qa.json")
CORPUS = os.path.join(DATA_DIR, "corpus")
OUT_DIR = os.path.join(OUTPUT_DIR, "corpus_qa")
MONTHS = [f"M{i}" for i in range(1, 13)]
DEFAULT_BUDGETS = (2000, 4000, 8000, 16000)
WINDOW_BINS = (
    ("near", 0, 30000),
    ("mid", 30000, 80000),
    ("far", 80000, 10**9),
)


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


def window_bin(n: int | None) -> str:
    if n is None:
        return "unknown"
    for name, lo, hi in WINDOW_BINS:
        if lo <= n < hi:
            return name
    return "unknown"


def load_stream() -> list[dict]:
    msgs = []
    offset = 0
    for m in MONTHS:
        rows = json.load(open(os.path.join(CORPUS, f"{m}_pilot.json"), encoding="utf-8"))
        for r in rows:
            msgs.append({
                "month": m,
                "turn": r["turn"],
                "role": r["role"],
                "text": r["text"],
                "offset": offset,
            })
            offset += len(r["text"])
    return msgs


def mean(xs: list[float]) -> float:
    return round(sum(xs) / len(xs), 4) if xs else 0.0


def agg(rows: list[dict], key: str) -> dict:
    vals = [float(r[key]) for r in rows]
    return {
        "n": len(rows),
        "mean": mean(vals),
        "full": sum(1 for v in vals if v >= 0.999),
        "full_pct": round(sum(1 for v in vals if v >= 0.999) / len(vals), 4) if vals else 0,
        "ge50": sum(1 for v in vals if v >= 0.5),
        "ge50_pct": round(sum(1 for v in vals if v >= 0.5) / len(vals), 4) if vals else 0,
    }


def evaluate(qa: dict, stream: list[dict], *, budgets: tuple[int, ...]) -> dict:
    questions = qa["questions"]
    q_off = {}
    for msg in stream:
        q_off[(msg["month"], msg["turn"], msg["role"])] = msg["offset"]

    evidence_rows = []
    recency_rows = {b: [] for b in budgets}

    for q in questions:
        kw = q.get("keywords") or []
        sent = q.get("sentences") or []
        quotes = [e.get("quote") or "" for e in q.get("evidence") or []]
        gold_tids = [e.get("turn_id") for e in q.get("evidence") or [] if e.get("turn_id")]
        ev_text = evidence_window(quotes)
        ev_sc = score_window(
            ev_text,
            keywords=kw,
            sentences=sent,
            gold_quotes=quotes,
            gold_turn_ids=gold_tids,
            category=q.get("category"),
            optional_keywords=q.get("optional_keywords") or [],
        )
        evidence_rows.append({
            "qa_id": q["qa_id"],
            "category": q["category"],
            "window_chars": q.get("window_chars"),
            "window_bin": window_bin(q.get("window_chars")),
            "n_keywords": len(kw),
            "n_sentences": len(sent),
            **ev_sc,
        })

        qp = q.get("question_point") or {}
        off = q_off.get((qp.get("month"), qp.get("turn"), qp.get("role", "user")))
        if off is None:
            continue
        for b in budgets:
            text = recency_window(stream, off, b)
            sc = score_window(
                text,
                keywords=kw,
                sentences=sent,
                gold_quotes=quotes,
                gold_turn_ids=gold_tids,
                category=q.get("category"),
                optional_keywords=q.get("optional_keywords") or [],
            )
            recency_rows[b].append({
                "qa_id": q["qa_id"],
                "category": q["category"],
                "window_bin": window_bin(q.get("window_chars")),
                "window_chars": q.get("window_chars"),
                **sc,
            })

    def pack(rows: list[dict]) -> dict:
        by_cat = {
            cat: {
                "combined": agg([r for r in rows if r["category"] == cat], "combined"),
                "turn": agg([r for r in rows if r["category"] == cat], "turn_score"),
                "keyword": agg([r for r in rows if r["category"] == cat], "keyword_score"),
                "sentence": agg([r for r in rows if r["category"] == cat], "sentence_score"),
            }
            for cat in sorted({r["category"] for r in rows})
        }
        by_win = {
            name: agg([r for r in rows if r["window_bin"] == name], "combined")
            for name, _lo, _hi in WINDOW_BINS
        }
        misses = [
            {
                "qa_id": r["qa_id"],
                "category": r["category"],
                "window_bin": r["window_bin"],
                "turn_score": r.get("turn_score"),
                "keyword_score": r["keyword_score"],
                "sentence_score": r["sentence_score"],
                "combined": r["combined"],
            }
            for r in rows if r["combined"] < 0.5
        ]
        return {
            "combined": agg(rows, "combined"),
            "turn": agg(rows, "turn_score"),
            "keyword": agg(rows, "keyword_score"),
            "sentence": agg(rows, "sentence_score"),
            "by_category": by_cat,
            "by_window": by_win,
            "below_0.5": misses,
        }

    return {
        "scoring": qa.get("scoring") or {
            "mode": "mixed",
            "combined": "0.5 * turn + 0.5 * keyword",
        },
        "evidence_oracle": pack(evidence_rows),
        "recency": {str(b): pack(recency_rows[b]) for b in budgets},
        "evidence_rows": evidence_rows,
        "recency_rows": {str(b): recency_rows[b] for b in budgets},
    }


def write_summary(payload: dict, budgets: tuple[int, ...]) -> None:
    ev = payload["evidence_oracle"]
    lines = [
        "# 混合评分（轮次 + 关键词）",
        "",
        "命中定义：金标轮有没有被召回（turn_id 或原文进窗口），召回原文里有没有关键词。",
        "`combined = 0.5 * turn_score + 0.5 * keyword_score`。sentence 只作诊断。",
        "关键词可在任意被召回的原文里命中（例如「柯基」不止一轮出现过）。",
        "时序题不要求对话里写出「三月」——月份在 turn_id 上，窗口里要的是事件词。",
        "",
        "## Evidence oracle（把金标原文拼起来，检查测试点是否自洽）",
        "",
        f"- combined 均分 **{ev['combined']['mean']:.1%}** · 满分 {ev['combined']['full']}/{ev['combined']['n']} · ≥0.5 {ev['combined']['ge50']}/{ev['combined']['n']}",
        f"- 轮次 {ev['turn']['mean']:.1%} · 词组 {ev['keyword']['mean']:.1%} · 句子(诊断) {ev['sentence']['mean']:.1%}",
        "",
        "| 题型 | n | combined | 轮次 | 词组 |",
        "|---|---:|---:|---:|---:|",
    ]
    for cat, a in ev["by_category"].items():
        lines.append(
            f"| {cat} | {a['combined']['n']} | {a['combined']['mean']:.1%} | "
            f"{a['turn']['mean']:.1%} | {a['keyword']['mean']:.1%} |"
        )
    lines += [
        "",
        "## Recency buffer（提问点之前最近 N 字，无检索）",
        "",
        "| budget | combined | 轮次 | 词组 | ≥0.5 |",
        "|---:|---:|---:|---:|---:|",
    ]
    for b in budgets:
        r = payload["recency"][str(b)]
        lines.append(
            f"| {b} | {r['combined']['mean']:.1%} | {r['turn']['mean']:.1%} | "
            f"{r['keyword']['mean']:.1%} | {r['combined']['ge50']}/{r['combined']['n']} |"
        )
    r2 = payload["recency"][str(budgets[0])]
    lines += [
        "",
        f"### recency@{budgets[0]} 按距离",
        "",
        "| 分层 | n | combined |",
        "|---|---:|---:|",
    ]
    labels = {"near": "<30k", "mid": "30k–80k", "far": ">80k"}
    for name, a in r2["by_window"].items():
        lines.append(f"| {name} {labels.get(name, '')} | {a['n']} | {a['mean']:.1%} |")

    lows = ev.get("below_0.5") or []
    if lows:
        lines += ["", f"### evidence oracle combined < 0.5（{len(lows)}，测试点本身没盖住）", ""]
        for m in lows[:40]:
            lines.append(
                f"- `{m['qa_id']}` [{m['category']}] turn={m.get('turn_score', 0):.2f} "
                f"kw={m['keyword_score']:.2f} comb={m['combined']:.2f}"
            )

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "summary.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {path}", flush=True)


def main() -> int:
    _setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--budgets", default="2000,4000,8000,16000")
    args = ap.parse_args()
    budgets = tuple(int(x) for x in args.budgets.split(",") if x.strip())

    qa = json.load(open(QA_PATH, encoding="utf-8"))
    if "keywords" not in (qa.get("questions") or [{}])[0]:
        raise SystemExit("qa.json has no keywords — run python test/_qa_finalize.py first")
    stream = load_stream()
    payload = evaluate(qa, stream, budgets=budgets)

    os.makedirs(OUT_DIR, exist_ok=True)
    slim = {
        "scoring": payload["scoring"],
        "evidence_oracle": payload["evidence_oracle"],
        "recency": payload["recency"],
    }
    with open(os.path.join(OUT_DIR, "eval_window.json"), "w", encoding="utf-8") as f:
        json.dump(slim, f, ensure_ascii=False, indent=2)
        f.write("\n")
    with open(os.path.join(OUT_DIR, "eval_window_rows.json"), "w", encoding="utf-8") as f:
        json.dump({
            "evidence_rows": payload["evidence_rows"],
            "recency_rows": payload["recency_rows"],
        }, f, ensure_ascii=False, indent=2)
        f.write("\n")

    write_summary(payload, budgets)
    ev = payload["evidence_oracle"]
    print(
        f"evidence oracle  combined={ev['combined']['mean']:.1%}  "
        f"turn={ev['turn']['mean']:.1%}  kw={ev['keyword']['mean']:.1%}",
        flush=True,
    )
    for b in budgets:
        r = payload["recency"][str(b)]
        print(
            f"recency@{b:<5} combined={r['combined']['mean']:.1%}  "
            f"turn={r['turn']['mean']:.1%}  kw={r['keyword']['mean']:.1%}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
