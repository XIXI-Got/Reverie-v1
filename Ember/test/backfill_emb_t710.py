# -*- coding: utf-8 -*-
"""回填 408 张卡的 embedding 向量（导入时未传 ember_embedding）。"""
import asyncio, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_store import CardStore  # noqa: E402
from ember_embedding import EmberEmbeddingStore  # noqa: E402


async def main():
    cfg = load_config()
    emb = EmberEmbeddingStore(cfg)
    print("embedding enabled:", emb.enabled, "model:", emb.model, flush=True)
    if not emb.enabled:
        print("ERROR: embedding disabled / no api_key", flush=True)
        return 1
    cards = CardStore(cfg).list_all()
    print("cards:", len(cards), flush=True)
    n = 0
    for i, c in enumerate(cards, 1):
        title = str(c.get("title") or "")
        summary = str(c.get("summary") or "")
        labels = ", ".join(str(l) for l in (c.get("topic_labels") or []))
        text = f"{title}\n{summary}\n{labels}"
        ok = await emb.generate_and_store(str(c["id"]), "card", text)
        if ok:
            n += 1
        if i % 50 == 0:
            print("progress: %d/%d (ok=%d)" % (i, len(cards), n), flush=True)
    print("done, vectors=%d/%d" % (n, len(cards)), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))