#!/usr/bin/env python3
"""检查 core/buckets 污染（只读）：dream 桶重复数量 + 总桶数"""
import glob
import json
import os
from collections import Counter

base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core", "buckets")
files = glob.glob(os.path.join(base, "*.json"))
names = []
for f in files:
    try:
        b = json.load(open(f, encoding="utf-8"))
        names.append((b.get("metadata") or {}).get("name") or (b.get("id") or "")[:8])
    except Exception:
        pass
print("core/buckets 总桶数:", len(files), flush=True)
for n, c in Counter(names).most_common(12):
    print(f"   {n} x{c}", flush=True)
