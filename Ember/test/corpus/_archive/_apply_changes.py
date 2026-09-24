# -*- coding: utf-8 -*-
"""Apply M{n}_changes.json (old->new list) to M{n}_pilot.json for one or more months.
Usage: python _apply_changes.py M1 M2 M4 ...
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def apply(month: str):
    changes = json.loads((HERE / f"{month}_changes.json").read_text(encoding="utf-8"))
    text = (HERE / f"{month}_pilot.json").read_text(encoding="utf-8")
    applied = 0
    missing = []
    for c in changes:
        old, new = c["old"], c["new"]
        if old in text:
            text = text.replace(old, new, 1)
            applied += 1
        else:
            missing.append((c.get("turn"), c.get("role"), old[:30]))
    (HERE / f"{month}_pilot.json").write_text(text, encoding="utf-8")
    data = json.loads(text)
    print(f"{month}: applied {applied}/{len(changes)}, missing {len(missing)}, turns {len(data)}")
    for m in missing:
        print("   MISS", m)


if __name__ == "__main__":
    for month in sys.argv[1:]:
        apply(month)
