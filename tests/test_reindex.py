#!/usr/bin/env python3
"""reindex_card / reindex_bucket tool behavior without a live embedding API."""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for p in (EMBER, EMBER / "core", EMBER / "stores"):
    sys.path.insert(0, str(p))

passed = failed = 0


def check(name, cond, details=""):
    global passed, failed
    if cond:
        print(f"[PASS] {name}")
        passed += 1
    else:
        print(f"[FAIL] {name}")
        if details:
            print(f"       {details}")
        failed += 1


class FakeEmb:
    def __init__(self, enabled=True, ok=True):
        self.enabled = enabled
        self.ok = ok
        self.calls = []
        self.stored = {"card_old": [0.1, 0.2]}

    async def generate_and_store(self, item_id, item_type, text):
        self.calls.append((item_id, item_type, text))
        if not self.ok:
            return False
        self.stored[item_id] = [0.9, 0.1]
        return True


class FakeBucketEmb:
    def __init__(self, enabled=True, ok=True):
        self.enabled = enabled
        self.ok = ok
        self.calls = []
        self.stored = {}

    async def generate_and_store(self, bucket_id, content):
        self.calls.append((bucket_id, content))
        if not self.ok:
            return False
        self.stored[bucket_id] = [0.9, 0.1]
        return True


class FakeCards:
    def __init__(self, cards):
        self.cards = cards

    def get(self, cid):
        return self.cards.get(cid)

    def list_all(self):
        return list(self.cards.values())


class FakeBuckets:
    def __init__(self, buckets):
        self.buckets = buckets

    async def get(self, bid):
        return self.buckets.get(bid)


async def run():
    from reindex import card_embed_text, reindex_card, reindex_bucket

    card = {
        "id": "card_1",
        "title": "title-x",
        "summary": "sum-y",
        "excerpt": "UNIQUE_BODY_TOKEN",
        "topic_labels": ["lab"],
    }
    text = card_embed_text(card)
    check("embed text includes body", "UNIQUE_BODY_TOKEN" in text)
    check("embed text includes title", "title-x" in text)

    store = FakeCards({"card_1": card})
    missing = await reindex_card("nope", card_store=store, ember_embedding=FakeEmb())
    check("missing card errors", "不存在" in missing)

    down = FakeEmb(enabled=False)
    down.stored["card_1"] = [0.1]
    res_down = await reindex_card("card_1", card_store=store, ember_embedding=down)
    check("embedding down errors", "不可用" in res_down)
    check("embedding down keeps old vector", down.stored.get("card_1") == [0.1])
    check("embedding down does not call generate", down.calls == [])

    fail = FakeEmb(ok=False)
    fail.stored["card_1"] = [0.1]
    res_fail = await reindex_card("card_1", card_store=store, ember_embedding=fail)
    check("generate fail errors", "失败" in res_fail or "不可用" in res_fail)
    check("generate fail keeps old vector", fail.stored.get("card_1") == [0.1])

    ok_emb = FakeEmb()
    res_ok = await reindex_card("card_1", card_store=store, ember_embedding=ok_emb)
    check("reindex success", res_ok.startswith("已重算"), res_ok)
    check("reindex stored new vector", ok_emb.stored.get("card_1") == [0.9, 0.1])
    check("reindex text used body", "UNIQUE_BODY_TOKEN" in ok_emb.calls[0][2])

    buckets = FakeBuckets({})
    miss_b = await reindex_bucket("b1", bucket_mgr=buckets, embedding_engine=FakeBucketEmb())
    check("missing bucket errors", "不存在" in miss_b)

    buckets = FakeBuckets({"b1": {"id": "b1", "content": "bucket body"}})
    cards = FakeCards({
        "card_1": {**card, "source_bucket": "b1"},
        "card_other": {"id": "card_other", "excerpt": "nope", "source_bucket": "other"},
    })
    b_emb = FakeBucketEmb()
    c_emb = FakeEmb()
    res_b = await reindex_bucket(
        "b1",
        bucket_mgr=buckets,
        embedding_engine=b_emb,
        card_store=cards,
        ember_embedding=c_emb,
    )
    check("bucket reindexed", "已重算桶向量" in res_b, res_b)
    check("related card reindexed", any(c[0] == "card_1" for c in c_emb.calls), str(c_emb.calls))
    check("unrelated card skipped", all(c[0] != "card_other" for c in c_emb.calls), str(c_emb.calls))


def main():
    asyncio.run(run())
    print("=" * 64)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 64)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
