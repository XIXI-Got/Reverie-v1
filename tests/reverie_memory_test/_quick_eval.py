"""Quick Ember recall evaluator �� 5 facts, no injection phase, just breath()."""
import requests, json, time, os, sys
sys.stdout.reconfigure(encoding='utf-8')

API = "http://localhost:1314"
HIT = 0.5

# Facts expected to exist from previous partial test runs (turns 1-85)
# These are copied from test_data.json facts with injection <= 85
QUICK_FACTS = [
    ("��ס�����",        ["��Ϫ","ʪ��","����"]),
    ("�ҽ�ʲô���֣�",      ["������","����"]),
    ("�ҵ�è��ʲô��",      ["����"]),
    ("�ҹ���ʲôʳ�",    ["����","����","����"]),
    ("����ϲ�������Ʒ�ƣ�", ["��Ÿ"]),
]

def score(result, keywords):
    hits_data = result.get("data", {}).get("hits", [])
    content = json.dumps(hits_data, ensure_ascii=False).lower()
    hits = [kw for kw in keywords if kw.lower() in content]
    return len(hits) / len(keywords) if keywords else 0, hits

ok = 0
total = 0
for query, kws in QUICK_FACTS:
    total += 1
    try:
        r = requests.post(f"{API}/api/breath", json={"query": query, "top_k": 5}, timeout=30)
        s, hits = score(r.json(), kws)
        passed = "PASS" if s >= HIT else "FAIL"
        if s >= HIT:
            ok += 1
        print(f"  [{passed}] {s:.0%}  {query[:30]}  hits={hits}")
    except Exception as e:
        print(f"  [ERR]  {query[:30]}  {e}")

print(f"\nResult: {ok}/{total} = {ok/total:.0%}")

# Save
with open("tests/reverie_memory_test/results/run_ember_quick.json","w",encoding="utf-8") as f:
    json.dump({"recall": f"{ok}/{total}", "pct": f"{ok/total:.0%}"}, f, ensure_ascii=False)
