# -*- coding: utf-8 -*-
"""Apply the subagent's 114 6th-grade rewrites to M3_pilot.json."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
changes = json.loads((HERE / "M3_pilot_rewritten.json").read_text(encoding="utf-8"))
text = (HERE / "M3_pilot.json").read_text(encoding="utf-8")

applied = 0
missing = []
for c in changes:
    old, new = c["old"], c["new"]
    if old in text:
        text = text.replace(old, new, 1)
        applied += 1
    else:
        missing.append((c["turn"], c["role"], old[:30]))

(HERE / "M3_pilot.json").write_text(text, encoding="utf-8")
print("applied", applied, "of", len(changes))
print("missing count:", len(missing))
for m in missing:
    print("  MISSING turn", m[0], m[1], "->", m[2])

data = json.loads(text)
print("JSON valid, turns:", len(data))
