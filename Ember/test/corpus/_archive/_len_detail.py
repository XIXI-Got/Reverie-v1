# -*- coding: utf-8 -*-
import json, io, sys, os, collections
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
d = json.load(open(r"F:\AI_Sandbox\Reverie-v1\Ember\test\corpus\M1.json", encoding="utf-8"))

# 完整长度分布
for role in ["user", "ai"]:
    lens = [len(x["text"]) for x in d if x["role"]==role]
    print("=== %s 长度分布（共 %d 条）===" % (role, len(lens)))
    c = collections.Counter()
    for l in lens:
        if l < 10: c["<10"] += 1
        elif l <= 20: c["10-20"] += 1
        elif l <= 40: c["21-40"] += 1
        elif l <= 60: c["41-60"] += 1
        elif l <= 80: c["61-80"] += 1
        elif l <= 120: c["81-120"] += 1
        elif l <= 200: c["121-200"] += 1
        else: c[">200"] += 1
    for k in ["<10","10-20","21-40","41-60","61-80","81-120","121-200",">200"]:
        print("  %-8s: %d" % (k, c.get(k,0)))
    print()

# 看最长的 user 文本（是否有长讨论，只是没被统计）
long_user = sorted([(x["turn"], len(x["text"]), x["text"]) for x in d if x["role"]=="user"], key=lambda x:-x[1])[:5]
print("=== 最长的 5 条 user ===")
for t, l, txt in long_user:
    print("  turn%d (%d字): %s" % (t, l, txt[:60]))