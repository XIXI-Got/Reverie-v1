#!/usr/bin/env python3
"""卡尺寸统计（只读）"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_store import CardStore  # noqa: E402

cards = CardStore(load_config()).list_all()
fields = {
    "title": lambda c: len(c.get("title") or ""),
    "summary": lambda c: len(c.get("summary") or ""),
    "excerpt": lambda c: len(c.get("excerpt") or ""),
    "content": lambda c: len(c.get("content") or ""),
    "title+summary+excerpt": lambda c: len(c.get("title") or "") + len(c.get("summary") or "") + len(c.get("excerpt") or ""),
}
import statistics
print("卡总数:", len(cards), flush=True)
for name, fn in fields.items():
    vals = [fn(c) for c in cards]
    print(f"{name}: 均 {statistics.mean(vals):.0f} / 中位 {statistics.median(vals):.0f} / min {min(vals)} / max {max(vals)}", flush=True)
