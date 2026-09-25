#!/usr/bin/env python3
"""存量卡向量回填（启用 embedding 后）：
对 test store 全部可检索卡（done/无状态）生成向量：text = title + summary + topic_labels
（与 live_card_annotate done 分支的向量文本一致）
用法: python test/backfill_card_embeddings.py
"""
import asyncio
import json
import os
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.dirname(TOOLS_DIR)
ROOT = os.path.dirname(TEST_DIR)
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(TEST_DIR, "data-test-buckets")

from utils import load_config  # noqa: E402
from card_store import CardStore  # noqa: E402
from ember_embedding import EmberEmbeddingStore  # noqa: E402


async def main() -> int:
    cfg = load_config()
    store = CardStore(cfg)
    emb = EmberEmbeddingStore(cfg)
    print(f"[emb] enabled={emb.enabled} model={emb.model} db={emb.db_path}", flush=True)
    if not emb.enabled:
        print("[emb] embedding disabled, abort", flush=True)
        return 1

    cards = store.list_all()
    ok = 0
    skipped = 0
    for c in cards:
        cid = str(c.get("id") or "")
        if not cid:
            continue
        # 只回填可检索卡：done 或 无状态
        st = str(c.get("annotate_status") or "")
        if st not in ("", "done"):
            skipped += 1
            continue
        title = str(c.get("title") or "")
        summary = str(c.get("summary") or "")
        labels = ", ".join(str(x) for x in (c.get("topic_labels") or [])[:8])
        text = f"{title}\n{summary}\n{labels}".strip()
        if not text:
            skipped += 1
            continue
        try:
            await emb.generate_and_store(cid, "card", text)
            ok += 1
        except Exception as e:
            print(f"[emb] FAIL {cid[:14]}: {e}", flush=True)
    print(f"[emb] backfilled={ok} skipped={skipped} total={len(cards)}", flush=True)

    # 验证：无重叠对直接查向量
    for q in ("减肥", "失眠"):
        hits = await emb.search_by_text(q, top_k=5, item_type="card")
        print(f"[emb] 向量检索 q={q}: {len(hits)} hits", flush=True)
        for item_id, itype, sim in hits[:3]:
            print(f"    {item_id[:16]} sim={sim:.3f}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
