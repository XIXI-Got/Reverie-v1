# -*- coding: utf-8 -*-
"""Regenerate M3_pilot_user.json / _ai.json splits + readable html/md from M3_pilot.json."""
import json
from pathlib import Path
import _export_readable as ex

HERE = Path(__file__).resolve().parent

rows = json.loads((HERE / "M3_pilot.json").read_text(encoding="utf-8"))
users = [r for r in rows if r["role"] == "user"]
ais = [r for r in rows if r["role"] == "ai"]

(HERE / "M3_pilot_user.json").write_text(
    json.dumps(users, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
(HERE / "M3_pilot_ai.json").write_text(
    json.dumps(ais, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

print(ex.export_html("M3_pilot", ex.TITLES["M3_pilot"]))
print(ex.export_md("M3_pilot", ex.TITLES["M3_pilot"]))
print("splits written:", len(users), "user /", len(ais), "ai")
