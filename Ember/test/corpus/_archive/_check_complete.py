# -*- coding: utf-8 -*-
import json, io, sys, os, collections
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

for m in ["M1", "M2", "M3", "M4", "M5"]:
    p = r"F:\AI_Sandbox\Reverie-v1\Ember\test\corpus\%s.json" % m
    d = json.load(open(p, encoding="utf-8"))
    roles = collections.Counter(x.get("role") for x in d)
    turns = sorted(set(x["turn"] for x in d))
    n_user = roles.get("user", 0)
    n_ai = roles.get("ai", 0)
    contiguous = turns == list(range(min(turns), max(turns)+1))
    every2 = all(collections.Counter(x["turn"] for x in d)[t]==2 for t in turns)

    user_lens = [len(x["text"]) for x in d if x["role"]=="user"]
    ai_lens = [len(x["text"]) for x in d if x["role"]=="ai"]
    long_u = sum(1 for l in user_lens if l>=150)
    long_a = sum(1 for l in ai_lens if l>=150)

    print("[%s] turn=%d user=%d ai=%d 连续=%s 每turn2条=%s 长讨论(user>=150)=%d" % (
        m, len(turns), n_user, n_ai, contiguous, every2, long_u))