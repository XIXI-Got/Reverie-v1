# -*- coding: utf-8 -*-
"""批量导入 corpus_710.json -> 批量切片（TopicSlicer，字符+话题切）。
清空旧卡片/链/标签/组/卡向量，然后导入并同步切片。
"""
import asyncio, json, os, sys, sqlite3, glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))

BUCKETS = os.path.join(ROOT, "test", "data-t710-buckets")
os.environ["REVERIE_BUCKETS_DIR"] = BUCKETS
CORPUS = os.path.join(ROOT, "test", "data-t710", "corpus_710.json")

from utils import load_config  # noqa: E402
from import_conversation import ImportConversationPipeline  # noqa: E402


def clear_stores():
    for sub in ("cards", "chains", "labels", "groups"):
        d = os.path.join(BUCKETS, sub)
        if os.path.isdir(d):
            for fp in glob.glob(os.path.join(d, "*.json")):
                try:
                    os.remove(fp)
                except OSError as e:
                    print("  [clear] remove failed %s: %s" % (fp, e))
            for fp in glob.glob(os.path.join(d, "*.json.lock")):
                try:
                    os.remove(fp)
                except OSError:
                    pass
    db = os.path.join(BUCKETS, "ember_embeddings.db")
    if os.path.isfile(db):
        conn = sqlite3.connect(db)
        cur = conn.execute("DELETE FROM ember_embeddings WHERE item_type = 'card'")
        conn.commit()
        print("  [clear] 删除 card 向量:", cur.rowcount)
        conn.close()


def corpus_to_rounds(corpus):
    conv = corpus["conversation"]
    by_turn = {}
    for row in conv:
        tn = int(row.get("turn") or 0)
        role = str(row.get("role") or "")
        text = str(row.get("text") or "")
        d = by_turn.setdefault(tn, {"user": [], "ai": []})
        if role == "user":
            d["user"].append(text)
        elif role in ("ai", "assistant"):
            d["ai"].append(text)
    rounds = []
    for tn in sorted(by_turn):
        u = "\n".join(by_turn[tn]["user"]).strip()
        a = "\n".join(by_turn[tn]["ai"]).strip()
        if u or a:
            rounds.append({"round": tn, "user": u, "assistant": a})
    return rounds


async def main():
    cfg = load_config()
    print("=== 清空旧数据 ===", flush=True)
    clear_stores()

    corpus = json.load(open(CORPUS, encoding="utf-8"))
    rounds = corpus_to_rounds(corpus)
    print("rounds 数:", len(rounds), flush=True)

    pipe = ImportConversationPipeline(cfg)
    print("=== 导入链（不切片） ===", flush=True)
    res = await pipe.import_rounds(
        rounds,
        title="T710 批量切片回放",
        apply_slice=False,
        memory_group_label="T710 批量切片",
        source="import:t710",
    )
    chain_id = res["chain_id"]
    print("chain_id:", chain_id, "turn_count:", res.get("turn_count"), flush=True)

    print("=== 同步切片（TopicSlicer 字符+话题切） ===", flush=True)
    out = await pipe.run_slice_now(chain_id)
    print("slice_status:", out.get("slice_status"), "card_count:", out.get("card_count"), flush=True)
    print("validation_errors:", out.get("validation_errors"), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))