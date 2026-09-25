# -*- coding: utf-8 -*-
import json, io, sys, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

def tail(p, n=2):
    d = json.load(open(p, encoding="utf-8"))
    return [(x["turn"], x["role"], x["text"]) for x in d][-n*2:]

def head(p, n=2):
    d = json.load(open(p, encoding="utf-8"))
    return [(x["turn"], x["role"], x["text"]) for x in d][:n*2]

for prev, nxt in [("M1","M2"), ("M2","M3"), ("M3","M4"), ("M4","M5")]:
    print("="*60)
    print("%s -> %s" % (prev, nxt))
    print("--- %s last 2 turns ---" % prev)
    for t, r, txt in tail(r"F:\AI_Sandbox\Reverie-v1\Ember\test\corpus\%s.json" % prev):
        print("  [%s%d] %s" % (r, t, txt[:70]))
    print("--- %s first 2 turns ---" % nxt)
    for t, r, txt in head(r"F:\AI_Sandbox\Reverie-v1\Ember\test\corpus\%s.json" % nxt):
        print("  [%s%d] %s" % (r, t, txt[:70]))