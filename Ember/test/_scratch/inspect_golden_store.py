#!/usr/bin/env python3
"""检查 golden 种子与两个 golden store 的污染情况"""
import glob
import json
import os

SCRATCH_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.dirname(SCRATCH_DIR)
import sys

sys.path.insert(0, TEST_DIR)
from _paths import DATA_DIR  # noqa: E402

ROOT = os.path.dirname(TEST_DIR)
gpath = os.path.join(DATA_DIR, "golden_retrieval.json")
g = json.load(open(gpath, encoding="utf-8"))
print("golden buckets:", len(g["buckets"]), flush=True)
for b in g["buckets"]:
    if "梦" in (b.get("content") or "") or "dream" in (b.get("key") or ""):
        print("  seed:", b.get("key"), "|", (b.get("name") or ""), "|", (b.get("content") or "")[:44], flush=True)
for d in ("test/golden-buckets", "test/data-golden-buckets"):
    bd = os.path.join(ROOT, d, "buckets")
    files = glob.glob(os.path.join(bd, "*.json")) if os.path.isdir(bd) else []
    names = []
    for f in files:
        try:
            b = json.load(open(f, encoding="utf-8"))
            names.append((b.get("metadata") or {}).get("name") or b.get("id", "")[:8])
        except Exception:
            pass
    print(d, "bucket 文件数:", len(files), flush=True)
    from collections import Counter
    for n, c in Counter(names).most_common(6):
        print("   ", n, "x", c, flush=True)
