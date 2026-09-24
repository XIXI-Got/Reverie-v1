#!/usr/bin/env python3
"""复刻 API breath 调用链：active_memory_query 进程内排查（为何 API 返回 0 而直接匹配有 30+）。"""
import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("core", "stores", "wander", "routers"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-test-buckets")

from utils import load_config  # noqa: E402
from bucket_manager import BucketManager  # noqa: E402
from memory_query import active_memory_query  # noqa: E402


async def main() -> None:
    cfg = load_config()
    bm = BucketManager(cfg)
    print(f"buckets_dir={cfg.get('buckets_dir')} match_mode={cfg.get('memory_match', {}).get('default_mode', 'fuzzy')}")
    for q in ["客户追加需求", "接口联调风险", "Redis 缓存重构"]:
        hits = await active_memory_query(q, cfg, bm, None, limit=10, project_id="")
        print(f"Q={q} -> hits={len(hits)}")
        for h in hits[:5]:
            print(f"    {h.get('id')} score={h.get('score')} src={h.get('source')} title={(h.get('title') or '')[:36]}")


asyncio.run(main())
