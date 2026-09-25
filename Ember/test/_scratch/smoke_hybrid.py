#!/usr/bin/env python3
"""冒烟测试：新 search_cards_hybrid（校准+因素）直接跑一条查询。"""
import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_surfacing import (  # noqa: E402
    calibrate_embedding_sim,
    card_boost_factors,
    search_cards_hybrid,
)
from ember_embedding import EmberEmbeddingStore  # noqa: E402


async def main() -> int:
    cfg = load_config()
    emb = EmberEmbeddingStore(cfg)
    print("cal(0.30)=", round(calibrate_embedding_sim(0.30, cfg), 3),
          "cal(0.50)=", round(calibrate_embedding_sim(0.50, cfg), 3),
          "cal(0.60)=", round(calibrate_embedding_sim(0.60, cfg), 3), flush=True)
    hits = await search_cards_hybrid("你还记得我叫什么名字吗？", cfg, ember_embedding=emb, limit=5)
    for h in hits:
        print(f"  {h['source']:9s} score={h['score']:.3f} imp={h.get('importance')} "
              f"rec={h.get('recency')} | {str(h['title'])[:40]}", flush=True)
    print("SMOKE OK" if hits else "SMOKE EMPTY", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
