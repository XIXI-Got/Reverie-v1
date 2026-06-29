import json, sys
sys.stdout.reconfigure(encoding="utf-8")
f = json.load(open("tests/reverie_memory_test/results/run_fuzzy_0.3.json", "r", encoding="utf-8"))
c = json.load(open("tests/reverie_memory_test/results/run_contextual_api.json", "r", encoding="utf-8"))
b = json.load(open("tests/reverie_memory_test/results/run_001.json", "r", encoding="utf-8"))
fm = {r["fact_id"]:r for r in f["recall_records"]}
cm = {r["fact_id"]:r for r in c["recall_records"]}
bm = {r["fact_id"]:r for r in b["recall_records"]}
print("=== Overall ===")
for run,lb in [(b,"001 Base"),(c,"ctx New"),(f,"fz New")]:
    t = len(run["recall_records"])
    pp = sum(1 for r2 in run["recall_records"] if r2.get("primary_score",0) >= 0.5)
    print(f"  {lb}: primary>=0.5 = {pp}/{t} = {pp/t:.0%}")

print()
print("=== B2 Primary Scores ===")
for fid in ["F036","F039","F059"]:
    bp = bm.get(fid,{}).get("primary_score",0)
    cp = cm.get(fid,{}).get("primary_score",0)
    fp = fm.get(fid,{}).get("primary_score",0)
    print(f"  {fid}: 001={bp:.0%}  ctx_new={cp:.0%}  fz_new={fp:.0%}")

print()
print("=== F039 contextual_api hits ===")
r = cm.get("F039",{})
hits = r.get("primary_hits",[])
print(f"  count={len(hits)}")
for h in hits[:3]:
    if isinstance(h, dict):
        print(f"  score={h.get('score')} title={h.get('title')}")
        print(f"  summary={h.get('summary','')[:200]}")
    else:
        print(f"  {str(h)[:200]}")
print()
print("=== F039 fuzzy_0.3 hits ===")
r2 = fm.get("F039",{})
hits2 = r2.get("primary_hits",[])
print(f"  count={len(hits2)}")
for h in hits2[:3]:
    if isinstance(h, dict):
        print(f"  score={h.get('score')} title={h.get('title')}")
        print(f"  summary={h.get('summary','')[:200]}")
    else:
        print(f"  {str(h)[:200]}")
