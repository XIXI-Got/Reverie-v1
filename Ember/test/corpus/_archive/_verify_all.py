# -*- coding: utf-8 -*-
"""Health-check all 12 months: JSON valid, 252 rows (126u/126a), turn 1-126 complete, red-line keywords."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MONTHS = ["M1_pilot", "M2_pilot", "M3_pilot", "M4_pilot", "M5_pilot", "M6_pilot",
          "M7_pilot", "M8_pilot", "M9_pilot", "M10_pilot", "M11_pilot", "M12_pilot"]

# red-line keywords: month -> list of words that must NOT appear (before the fact is due)
REDLINE = {
    "M1_pilot": ["面试", "复试", "链接", "重投", "订婚", "未婚夫", "开源", "挂导师"],
    "M2_pilot": ["面试", "复试", "重投", "订婚", "未婚夫", "开源", "挂导师"],
    "M4_pilot": ["面试", "复试", "重投", "订婚", "未婚夫", "开源", "挂导师"],
    "M5_pilot": ["面试", "复试", "重投", "订婚", "未婚夫", "开源", "挂导师"],
    "M6_pilot": ["重投", "订婚", "未婚夫", "开源", "挂导师"],
    "M7_pilot": ["重投", "开源", "挂导师"],
    "M8_pilot": ["重投", "订婚"],
    "M9_pilot": ["重投"],
    "M10_pilot": [],
    "M11_pilot": [],
    "M12_pilot": [],
}

for m in MONTHS:
    p = HERE / f"{m}.json"
    if not p.exists():
        print(f"{m}: MISSING FILE")
        continue
    try:
        rows = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"{m}: JSON ERROR {e}")
        continue
    users = sum(1 for r in rows if r["role"] == "user")
    ais = sum(1 for r in rows if r["role"] == "ai")
    turns = sorted({r["turn"] for r in rows})
    full = "".join(r["text"] for r in rows)
    hits = [w for w in REDLINE.get(m, []) if w in full]
    turn_ok = turns == list(range(1, 127))
    status = "OK" if (len(rows) == 252 and users == 126 and ais == 126 and turn_ok and not hits) else "ISSUE"
    print(f"{m}: {len(rows)} rows {users}u/{ais}a turn1-126={turn_ok} redline_hits={hits} -> {status}")
