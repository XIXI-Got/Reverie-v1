#!/usr/bin/env python3
"""只读核查：全库卡片的 标注面（标题/摘要/正文前1200）是否含 我叫/住在/名字/住 等词"""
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
for word in ["我叫", "住在", "名字", "叫"]:
    hits = []
    for c in cards:
        surf = (str(c.get("title") or "") + " " + str(c.get("summary") or "") + " "
                + str(c.get("excerpt") or "")[:1200])
        if word in surf:
            hits.append((c.get("id")[:12], str(c.get("title"))[:30]))
    print(f"[{word}] 标注面命中 {len(hits)} 卡", flush=True)
    for h in hits[:5]:
        print("   ", h, flush=True)
