# -*- coding: utf-8 -*-
import json, io, sys, os, collections
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

for m in ["M1", "M2", "M3", "M4", "M5"]:
    p = r"F:\AI_Sandbox\Reverie-v1\Ember\test\corpus\%s.json" % m
    if not os.path.exists(p):
        print("[%s] MISSING" % m)
        continue
    d = json.load(open(p, encoding="utf-8"))
    roles = collections.Counter(x.get("role") for x in d)
    turns = sorted(set(x["turn"] for x in d))
    n_user = roles.get("user", 0)
    n_ai = roles.get("ai", 0)

    user_lens = [len(x["text"]) for x in d if x["role"] == "user"]
    ai_lens = [len(x["text"]) for x in d if x["role"] == "ai"]

    def bucket(lens):
        c = collections.Counter()
        for l in lens:
            if l < 10: c["<10"] += 1
            elif l <= 40: c["10-40"] += 1
            elif l <= 80: c["41-80"] += 1
            elif l <= 150: c["81-150"] += 1
            elif l <= 300: c["151-300"] += 1
            else: c[">300"] += 1
        return c

    ub = bucket(user_lens)
    ab = bucket(ai_lens)
    long_user = sum(1 for l in user_lens if l >= 150)
    long_ai = sum(1 for l in ai_lens if l >= 150)
    contiguous = turns == list(range(min(turns), max(turns) + 1))

    print("=" * 60)
    print("[%s] turn=%d user=%d ai=%d contig=%s" % (m, len(turns), n_user, n_ai, contiguous))
    print("  user lens: %s" % dict(ub))
    print("  ai   lens: %s" % dict(ab))
    print("  long discussion: user>=150=%d, ai>=150=%d" % (long_user, long_ai))
    print("  avg: user %.0f, ai %.0f" % (sum(user_lens)/len(user_lens), sum(ai_lens)/len(ai_lens)))