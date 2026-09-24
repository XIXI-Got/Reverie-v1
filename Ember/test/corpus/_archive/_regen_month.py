# -*- coding: utf-8 -*-
"""Regenerate {stem}_user.json / {stem}_ai.json + readable md/html for any month.
Usage: python _regen_month.py M1_pilot M2_pilot ...
"""
import json
import sys
from pathlib import Path
import _export_readable as ex

HERE = Path(__file__).resolve().parent


def regen(stem: str):
    rows = json.loads((HERE / f"{stem}.json").read_text(encoding="utf-8"))
    users = [r for r in rows if r["role"] == "user"]
    ais = [r for r in rows if r["role"] == "ai"]
    (HERE / f"{stem}_user.json").write_text(
        json.dumps(users, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (HERE / f"{stem}_ai.json").write_text(
        json.dumps(ais, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    title = ex.TITLES.get(stem, stem)
    print(ex.export_html(stem, title))
    print(ex.export_md(stem, title))
    print(f"{stem}: {len(rows)} turns = {len(users)} user / {len(ais)} ai")


if __name__ == "__main__":
    for stem in sys.argv[1:]:
        regen(stem)
