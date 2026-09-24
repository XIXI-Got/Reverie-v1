#!/usr/bin/env python3
"""Golden 检索回归（评分 v2 验证护栏）：
- 从 Revery-v1/tests/golden_retrieval.json 载入 13 cases + 种子语料
- 隔离 store（test/data-golden-buckets），离线无 LLM/embedding
- 三 method：bucket_search / active_query / card_match
- 断言：expect_keys ⊆ top-K；输出逐 case 报告
用法: python test/golden_regression.py
"""
import asyncio
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("core", "stores", "wander", "routers"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-golden-buckets")

from utils import load_config  # noqa: E402
from bucket_manager import BucketManager  # noqa: E402
from card_store import CardStore  # noqa: E402
from card_surfacing import CardSurfacing  # noqa: E402

GOLDEN_PATH = os.path.join(ROOT, "..", "Reverie-v1", "tests", "golden_retrieval.json")
if not os.path.exists(GOLDEN_PATH):
    GOLDEN_PATH = r"F:\AI_Sandbox\Reverie-v1\tests\golden_retrieval.json"


async def seed(env: dict, golden: dict) -> None:
    bm, cfg = env["bucket_mgr"], env["config"]
    for item in golden.get("buckets") or []:
        bid = await bm.create(
            content=item["content"],
            tags=item.get("tags", []),
            importance=item.get("importance", 5),
            domain=item.get("domain", []),
            valence=item.get("valence", 0.5),
            arousal=item.get("arousal", 0.3),
            name=item.get("name"),
            bucket_type=item.get("type", "dynamic"),
        )
        env["bucket_key_to_id"][item["key"]] = bid
    store = CardStore(cfg)
    for item in golden.get("cards") or []:
        key = item["key"]
        cid = item.get("id") or f"gold{key}"
        store.save({
            "id": cid,
            "chain_id": item.get("chain_id", "goldchain01"),
            "segment_group": item.get("segment_group", "gold:segment"),
            "segment_index": int(item.get("segment_index", 1)),
            "segment_total": int(item.get("segment_total", 1)),
            "node_start": int(item.get("node_start", 1)),
            "node_end": int(item.get("node_end", 1)),
            "node_order": item.get("node_order", [1]),
            "title": item.get("title", key),
            "summary": item.get("summary", ""),
            "excerpt": item.get("excerpt", ""),
            "category": item.get("category", "个人记忆"),
            "topic_labels": item.get("topic_labels", []),
            "timeline_order": int(item.get("timeline_order", 1)),
            "annotate_status": "done",
        })
        env["card_key_to_id"][key] = cid
    env["card_sf"] = CardSurfacing(cfg)


async def run_retrieval(env: dict, case: dict) -> list[str]:
    method = case.get("method", "bucket_search")
    query = case["query"]
    top_k = int(case.get("top_k", 5))
    if method == "bucket_search":
        results = await env["bucket_mgr"].search(query, limit=top_k)
        return [str(r.get("id", "")) for r in results]
    if method == "active_query":
        from memory_query import active_memory_query
        results = await active_memory_query(query, env["config"], env["bucket_mgr"], None, limit=top_k)
        return [str(r.get("id", "")) for r in results]
    if method == "card_match":
        scored = env["card_sf"].matching_cards(query, limit=top_k)
        return [str(card.get("id", "")) for _, card in scored]
    raise ValueError(method)


async def main() -> int:
    cfg = load_config()
    golden = json.load(open(GOLDEN_PATH, encoding="utf-8"))
    env = {"config": cfg, "bucket_mgr": BucketManager(cfg),
           "bucket_key_to_id": {}, "card_key_to_id": {}, "card_sf": None}
    await seed(env, golden)

    rows = []
    passed = 0
    for case in golden["cases"]:
        method = case.get("method")
        expect = case.get("expect_keys") or []
        mapping = env["card_key_to_id"] if method == "card_match" else env["bucket_key_to_id"]
        expected_ids = {mapping[k] for k in expect if k in mapping}
        got = await run_retrieval(env, case)
        top = got[: int(case.get("top_k", 5))]
        missing = expected_ids - set(top)
        ok = not missing
        passed += ok
        rows.append({
            "id": case["id"], "method": method, "query": case["query"],
            "top_k": case.get("top_k"), "expect": expect,
            "got_top": top, "missing": sorted(missing), "PASS": ok,
        })
        print(f"[golden] {case['id']:16s} {method:14s} q={case['query']!r:22s} "
              f"expect={expect} -> {'PASS' if ok else 'FAIL missing=' + str(sorted(missing))}", flush=True)

    report = {"total": len(rows), "passed": passed, "failed": len(rows) - passed, "rows": rows}
    out = os.path.join(ROOT, "test", "output", "golden_regression.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"[golden] RESULT: {passed}/{len(rows)} PASS -> {out}", flush=True)
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
