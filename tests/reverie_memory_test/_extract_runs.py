import json, os, glob, datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
results_dir = os.path.join(SCRIPT_DIR, "results")
files = sorted(glob.glob(os.path.join(results_dir, "*.json")))

out_lines = ["## All Test Runs Summary\n"]
out_lines.append("| Run | Test Recall | Control | Halluc | Avg Score | Date |")
out_lines.append("|-----|------------|---------|--------|-----------|------|")

rows = []
for fp in files:
    name = os.path.basename(fp).replace(".json", "")
    if name == "comparison":
        continue
    try:
        d = json.load(open(fp, "r", encoding="utf-8"))
        rr = d.get("recall_records", [])
        cr = d.get("control_records", [])
        tr = d.get("trap_records", [])
        
        test_passed = sum(1 for r in rr if r.get("passed"))
        test_total = len(rr)
        ctrl_passed = sum(1 for r in cr if r.get("passed"))
        ctrl_total = len(cr)
        halluc = sum(1 for r in tr if r.get("hallucinated"))
        trap_total = len(tr)
        avg_score = sum(r.get("primary_score", 0) for r in rr) / len(rr) if rr else 0
        
        mtime = os.path.getmtime(fp)
        date_str = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")
        
        test_pct = f"{test_passed}/{test_total} ({test_passed/test_total*100:.0f}%)" if test_total else "-"
        ctrl_pct = f"{ctrl_passed}/{ctrl_total} ({ctrl_passed/ctrl_total*100:.0f}%)" if ctrl_total else "-"
        halluc_str = f"{halluc}/{trap_total}" if trap_total else "-"
        
        row = f"| {name} | {test_pct} | {ctrl_pct} | {halluc_str} | {avg_score:.2f} | {date_str} |"
        rows.append((date_str, row))
        
        # Per-checkpoint data
        chk = {}
        for r in rr:
            ck = r.get("tested_at_turn", 0)
            ps = r.get("primary_score", 0)
            p = r.get("passed", False)
            if ck not in chk:
                chk[ck] = {"count": 0, "passed": 0, "total_score": 0}
            chk[ck]["count"] += 1
            if p:
                chk[ck]["passed"] += 1
            chk[ck]["total_score"] += ps
        
        # Control by offset
        off = {}
        for r in cr:
            ofs = r.get("offset", "?")
            p = r.get("passed", False)
            if ofs not in off:
                off[ofs] = {"count": 0, "passed": 0}
            off[ofs]["count"] += 1
            if p:
                off[ofs]["passed"] += 1
        
    except Exception as e:
        row = f"| {name} | ERR: {e} | | | | |"
        rows.append(("0", row))

# Sort by date
rows.sort(key=lambda x: x[0])
out_lines.extend([r[1] for r in rows])

# Export as json for canvas
export = {"runs": {}}
for fp in files:
    name = os.path.basename(fp).replace(".json", "")
    if name == "comparison":
        continue
    try:
        d = json.load(open(fp, "r", encoding="utf-8"))
        rr = d.get("recall_records", [])
        tr = d.get("trap_records", [])
        run_data = {
            "test_total": len(rr),
            "test_passed": sum(1 for r in rr if r.get("passed")),
            "trap_total": len(tr),
            "trap_triggered": sum(1 for r in tr if r.get("hallucinated")),
            "avg_score": sum(r.get("primary_score", 0) for r in rr) / len(rr) if rr else 0,
            "checkpoints": {},
        }
        for r in rr:
            ck = r.get("tested_at_turn", 0)
            if ck not in run_data["checkpoints"]:
                run_data["checkpoints"][ck] = {"total": 0, "passed": 0, "total_score": 0}
            run_data["checkpoints"][ck]["total"] += 1
            if r.get("passed"):
                run_data["checkpoints"][ck]["passed"] += 1
            run_data["checkpoints"][ck]["total_score"] += r.get("primary_score", 0)
        export["runs"][name] = run_data
    except:
        pass

with open(os.path.join(SCRIPT_DIR, "_runs_data.json"), "w", encoding="utf-8") as f:
    json.dump(export, f, ensure_ascii=False, indent=2)

print("\n".join(out_lines))
