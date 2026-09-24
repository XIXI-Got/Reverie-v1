# -*- coding: utf-8 -*-
import json, io, sys, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
d = json.load(open(r"F:\AI_Sandbox\Reverie-v1\Ember\test\corpus\M2.json", encoding="utf-8"))
# 找出所有 user >=150 字的长讨论
longs = [(x["turn"], len(x["text"]), x["text"]) for x in d if x["role"]=="user" and len(x["text"])>=150]
print("M2 长讨论(user>=150字)共 %d 条：" % len(longs))
for t, l, txt in longs:
    print("\n[turn %d, %d字] %s" % (t, l, txt[:120]))