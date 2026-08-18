#!/usr/bin/env python3
"""A 类联想查询抽取 v2：找注入轮之后（+20 轮）的自然陈述句——
与事实实体词部分命中（1-2 词）但非原文复述，模拟真实联想触发场景。
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
corpus = json.load(open(os.path.join(ROOT, "test", "data-t710", "corpus_710.json"), encoding="utf-8"))
conv = corpus["conversation"]
facts = corpus["facts"]

# 每个 fact 的实体词（expected_keywords 中的专有部分，同义词组平铺）
def _flat_kws(fact):
    out = []
    for item in fact.get("expected_keywords") or []:
        if isinstance(item, (list, tuple)):
            out.extend(str(x).lower() for x in item if str(x).strip())
        else:
            out.append(str(item).lower())
    return out

fact_ents = []
for f in facts:
    kws = _flat_kws(f)
    # 实体词 = 长度≥2 的词
    ents = [k for k in kws if len(k) >= 2]
    fact_ents.append((f["fact_id"], f["content"], ents, f.get("injected_at_turns") or [0]))

def max_inj(inj):
    if isinstance(inj, (int, float)):
        return int(inj)
    return max(inj) if inj else 0

found = {}
for row in conv:
    if row.get("role") != "user":
        continue
    text = str(row.get("text") or "").strip()
    if not text or "?" in text or "？" in text or len(text) < 10 or len(text) > 70:
        continue
    low = text.lower()
    for fid, content, ents, inj in fact_ents:
        if fid in found:
            continue
        m = [e for e in ents if e and e in low]
        if 1 <= len(m) <= min(2, len(ents) - 1) and row["turn"] > max_inj(inj) + 20:
            # 非原文复述：命中词少于 2/3
            if len(m) < len(ents) * 0.66:
                found[fid] = {"turn": row["turn"], "text": text, "hit": m,
                              "fact": content, "injected": inj}
                break

print(f"找到 {len(found)} 条注入后自然陈述（候选 A 类联想查询）")
for fid, c in sorted(found.items(), key=lambda x: x[1]["turn"]):
    print(f"  {fid} | turn {c['turn']:>3} | 命中 {c['hit']} | {c['text'][:52]}")
