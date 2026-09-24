# -*- coding: utf-8 -*-
"""Load batch1 JSON, append rest pairs, write full month + batch2/3."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
STAMP = re.compile(r"(就对了|就行。|空就空|X就X|没给就对)")


def dump_month(name, rest_pairs):
    b1 = os.path.join(HERE, name + "_batch1.json")
    with open(b1, encoding="utf-8") as f:
        rows = json.load(f)
    assert rows[-1]["turn"] == 42, rows[-1]["turn"]
    for t, u, a in rest_pairs:
        rows.append({"turn": t, "role": "user", "text": u})
        rows.append({"turn": t, "role": "ai", "text": a})
    turns = [r["turn"] for r in rows if r["role"] == "user"]
    assert turns == list(range(1, 127)), (turns[0], turns[-1], len(turns))
    for fn, pred in (
        (name + ".json", lambda t: True),
        (name + "_batch2.json", lambda t: 43 <= t <= 84),
        (name + "_batch3.json", lambda t: 85 <= t <= 126),
    ):
        out = [r for r in rows if pred(r["turn"])]
        with open(os.path.join(HERE, fn), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    return rows


def report(tag, pairs, deep, leaks):
    print("=== %s rest === user avg %.0f  ai avg %.0f" % (
        tag,
        sum(len(p[1]) for p in pairs) / len(pairs),
        sum(len(p[2]) for p in pairs) / len(pairs)))
    bad = 0
    print("  deep %s:" % deep)
    for t in deep:
        u, a = next(p[1] for p in pairs if p[0] == t), next(p[2] for p in pairs if p[0] == t)
        uok, aok = 180 <= len(u) <= 420, 180 <= len(a) <= 420
        if not uok or not aok:
            bad += 1
        print("    T%d u%d %s | a%d %s" % (
            t, len(u), "ok" if uok else "LEN", len(a), "ok" if aok else "LEN"))
    hits = [p[0] for p in pairs if STAMP.search(p[2])]
    if hits:
        print("  STAMP", hits)
        bad += 1
    binq = [p[0] for p in pairs if "还是" in p[1] and ("你觉得" in p[1] or "你说这算" in p[1])]
    if binq:
        print("  QUIZ", binq)
        bad += 1
    blob = " ".join(p[1] + p[2] for p in pairs)
    leak_hit = [w for w in leaks if w in blob]
    if leak_hit:
        print("  LEAK", leak_hit)
        bad += 1
    nums = [p[0] for p in pairs]
    if nums != list(range(43, 127)):
        print("  TURNS", nums[0], nums[-1], len(nums))
        bad += 1
    if bad:
        raise SystemExit("%s rest checks failed" % tag)
    print("  %s rest OK" % tag)


WRAP = re.compile(r"([三四五六七八九十]月到这|[三四五六七八九十]月见|这月就到|下月继续)")


def dump_full(name, pairs):
    assert [p[0] for p in pairs] == list(range(1, 127)), (pairs[0][0], pairs[-1][0], len(pairs))
    rows = []
    for t, u, a in pairs:
        rows.append({"turn": t, "role": "user", "text": u})
        rows.append({"turn": t, "role": "ai", "text": a})
    for fn, pred in (
        (name + ".json", lambda t: True),
        (name + "_batch1.json", lambda t: 1 <= t <= 42),
        (name + "_batch2.json", lambda t: 43 <= t <= 84),
        (name + "_batch3.json", lambda t: 85 <= t <= 126),
    ):
        out = [r for r in rows if pred(r["turn"])]
        with open(os.path.join(HERE, fn), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    return rows


def report_full(tag, pairs, deep, leaks):
    print("=== %s full === user avg %.0f  ai avg %.0f" % (
        tag,
        sum(len(p[1]) for p in pairs) / len(pairs),
        sum(len(p[2]) for p in pairs) / len(pairs)))
    bad = 0
    print("  deep %s:" % deep)
    for t in deep:
        u, a = next(p[1] for p in pairs if p[0] == t), next(p[2] for p in pairs if p[0] == t)
        uok, aok = 180 <= len(u) <= 420, 180 <= len(a) <= 420
        if not uok or not aok:
            bad += 1
        print("    T%d u%d %s | a%d %s" % (
            t, len(u), "ok" if uok else "LEN", len(a), "ok" if aok else "LEN"))
    hits = [p[0] for p in pairs if STAMP.search(p[2])]
    if hits:
        print("  STAMP", hits)
        bad += 1
    wrap = [p[0] for p in pairs if WRAP.search(p[1] + p[2])]
    if wrap:
        print("  WRAP", wrap)
        bad += 1
    binq = [p[0] for p in pairs if "还是" in p[1] and ("你觉得" in p[1] or "你说这算" in p[1])]
    if binq:
        print("  QUIZ", binq)
        bad += 1
    blob = " ".join(p[1] + p[2] for p in pairs)
    leak_hit = [w for w in leaks if w in blob]
    if leak_hit:
        print("  LEAK", leak_hit)
        bad += 1
    if [p[0] for p in pairs] != list(range(1, 127)):
        print("  TURNS", pairs[0][0], pairs[-1][0], len(pairs))
        bad += 1
    print("  早上见", [p[0] for p in pairs if "早上见" in p[1] or "早上见" in p[2]])
    if bad:
        raise SystemExit("%s full checks failed" % tag)
    print("  %s full OK" % tag)


def tail_text(name, turns=(124, 125, 126)):
    path = os.path.join(HERE, name + ".json")
    with open(path, encoding="utf-8") as f:
        rows = json.load(f)
    lines = []
    for t in turns:
        u = next(r["text"] for r in rows if r["turn"] == t and r["role"] == "user")
        a = next(r["text"] for r in rows if r["turn"] == t and r["role"] == "ai")
        lines.append("T%d 沈砚：%s" % (t, u))
        lines.append("     AI：%s" % a)
    return "\n".join(lines)
