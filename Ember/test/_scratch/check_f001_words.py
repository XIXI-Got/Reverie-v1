#!/usr/bin/env python3
"""F001 核查：184 张卡的 标题/摘要/正文前1200/标签 里是否含 名字 / 记得。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_store import CardStore  # noqa: E402
from card_surfacing import _card_searchable  # noqa: E402

cards = CardStore(load_config()).list_all()
for word in ["名字", "记得"]:
    hits = []
    for c in cards:
        sb = _card_searchable(c)
        where = []
        if word in (c.get("title") or ""):
            where.append("标题")
        if word in (c.get("summary") or ""):
            where.append("摘要")
        if word in (c.get("excerpt") or "")[:1200]:
            where.append("正文前1200")
        if any(word in str(l) for l in (c.get("topic_labels") or [])):
            where.append("标签")
        if where:
            hits.append((c.get("id"), where, str(c.get("title"))[:36]))
    print(f"[{word}] 命中卡数: {len(hits)}", flush=True)
    for h in hits[:6]:
        print("  ", h, flush=True)
