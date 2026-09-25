# -*- coding: utf-8 -*-
"""One-shot finalize: regenerate all 12 months' derived files, then health-check them."""
import json
from pathlib import Path
import _regen_month
import _export_readable as ex

HERE = Path(__file__).resolve().parent
MONTHS = ["M1_pilot", "M2_pilot", "M3_pilot", "M4_pilot", "M5_pilot", "M6_pilot",
          "M7_pilot", "M8_pilot", "M9_pilot", "M10_pilot", "M11_pilot", "M12_pilot"]

print("=== regenerate derived files ===")
for m in MONTHS:
    if (HERE / f"{m}.json").exists():
        _regen_month.regen(m)

print("=== verify ===")
for m in MONTHS:
    p = HERE / f"{m}.json"
    if not p.exists():
        print(f"{m}: MISSING")
        continue
    rows = json.loads(p.read_text(encoding="utf-8"))
    users = sum(1 for r in rows if r["role"] == "user")
    ais = sum(1 for r in rows if r["role"] == "ai")
    turns = sorted({r["turn"] for r in rows})
    ok = len(rows) == 252 and users == 126 and ais == 126 and turns == list(range(1, 127))
    print(f"{m}: {len(rows)} rows {users}u/{ais}a {'OK' if ok else 'ISSUE'}")
