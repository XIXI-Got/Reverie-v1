# -*- coding: utf-8 -*-
import json, io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
d = json.load(open(r"F:\AI_Sandbox\Reverie-v1\Ember\test\corpus\M5.json", encoding="utf-8"))
# 最后 6 轮
tail = d[-12:]
print("M5 最后 6 轮:")
for x in tail:
    r = "user" if x["role"]=="user" else "ai"
    print("  [%s%d] %s" % (r, x["turn"], x["text"][:70]))