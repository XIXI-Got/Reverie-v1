#!/usr/bin/env python3
"""检查 run1-4 卡片在检索侧的可命中性（P1-4 召回失败的根因排查）。"""
import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("core", "stores", "wander", "routers"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-test-buckets")

from utils import load_config  # noqa: E402
from memory_service import MemoryService  # noqa: E402

QUERIES = ["客户追加需求", "接口联调风险", "跑步减脂", "Redis 缓存重构", "甘特图关键路径", "排期"]


async def main() -> None:
    cfg = load_config()
    ms = MemoryService(cfg)
    for q in QUERIES:
        try:
            data = await ms.breath_data(q, max_results=5, for_chat=True)
        except Exception as e:
            print(f"Q={q} -> ERROR {e}")
            continue
        items = data.get("items") or data.get("cards") or []
        print(f"Q={q} -> hits={len(items)}")
        for it in items[:3]:
            t = str(it.get("title") or it.get("name") or "")[:40]
            print(f"    {t} | score={it.get('score')} | src={it.get('source')}")
    # 卡片统计
    from card_store import CardStore
    store = CardStore(cfg)
    cards = store.list_all()
    live = [c for c in cards if str(c.get("segment_group") or "").startswith("live:")]
    done = [c for c in live if str(c.get("annotate_status") or "") == "done"]
    print(f"\ncard store: total={len(cards)} live={len(live)} live_done={len(done)}")


asyncio.run(main())
