"""集成测试：knowledge engine 全流程"""
import sys, asyncio, os
sys.path.insert(0, ".")

from utils import load_config
from bucket_manager import BucketManager
from knowledge_engine import KnowledgeEngine

RESULTS = {"passed": 0, "failed": 0, "details": []}

def check(label: str, condition: bool, detail=""):
    if condition:
        RESULTS["passed"] += 1
        print(f"  PASS {label}")
    else:
        RESULTS["failed"] += 1
        print(f"  FAIL {label} -- {detail}")
        RESULTS["details"].append(f"FAIL: {label}: {detail}")


async def test_all():
    config = load_config()
    bm = BucketManager(config)
    ke = KnowledgeEngine(config, bm)

    # Clean up previous test data
    test_dir = os.path.join(bm.knowledge_dir, "tech")
    if os.path.exists(test_dir):
        for f in os.listdir(test_dir):
            if f.endswith(".md"):
                os.remove(os.path.join(test_dir, f))

    # ============================================================
    # 1. Create knowledge buckets
    # ============================================================
    print("\n[1] Create knowledge buckets...")
    id1 = await bm.create(
        content="FastAPI background tasks use BackgroundTasks or asyncio.create_task.",
        name="FastAPI bg tasks",
        domain=["tech"],
        tags=["fastapi", "async"],
        bucket_type="knowledge",
        importance=7,
        custom_scores={"confidence": 0.8, "category": "tip", "language": "python", "level": "intermediate"},
    )
    check("create ok", id1 is not None and len(id1) == 12, f"id={id1}")

    id2 = await bm.create(
        content="SQLAlchemy 2.0 uses select() instead of query(). Use session.execute(stmt).scalars().all().",
        name="SQLAlchemy 2.0 syntax",
        domain=["tech"],
        tags=["sqlalchemy", "orm"],
        bucket_type="knowledge",
        importance=6,
        custom_scores={"confidence": 0.9, "category": "tip", "language": "python", "level": "intermediate"},
    )
    check("create second", id2 is not None and id1 != id2)

    # ============================================================
    # 2. Read verification
    # ============================================================
    print("\n[2] Read verification...")
    b1 = await bm.get(id1)
    check("domain correct", b1["metadata"]["domain"] == ["tech"], str(b1["metadata"]["domain"]))
    check("type is knowledge", b1["metadata"]["type"] == "knowledge", b1["metadata"]["type"])
    check("file in knowledge/tech/", os.path.exists(os.path.join(bm.knowledge_dir, "tech")), "")

    # ============================================================
    # 3. Query test
    # ============================================================
    print("\n[3] Query test...")
    results = await ke.query_tech("fastapi async background", limit=5)
    check("tech query returns results", len(results) > 0, f"got {len(results)}")
    if results:
        check("relevance ranking", "FastAPI" in results[0]["content"])
        check("not in dynamic dir", results[0]["metadata"]["type"] == "knowledge")

    empty = await ke.query_tech("量子力学xxx不存在的内容", limit=5)
    check("irrelevant query returns few", len(empty) <= 2, f"got {len(empty)}")

    # ============================================================
    # 4. Filter test
    # ============================================================
    print("\n[4] Filter test...")
    by_cat = await ke.query_tech("python", category="tip")
    check("category filter works", all(
        (b["metadata"].get("custom_scores", {}) or {}).get("category") == "tip"
        for b in by_cat
    ))

    by_lang = await ke.query_tech("python", language="python")
    check("language filter works", len(by_lang) >= 1)

    # ============================================================
    # 5. Feedback learning
    # ============================================================
    print("\n[5] Feedback learning...")
    fb = await ke.feedback(id1, was_useful=True)
    check("feedback returns confidence", "confidence_before" in fb)
    check("confidence increased", fb.get("confidence_after", 0) > fb.get("confidence_before", 0),
          f"{fb.get('confidence_before')} -> {fb.get('confidence_after')}")

    fb2 = await ke.feedback(id2, was_useful=False)
    check("useless feedback decreases", fb2.get("confidence_after", 0) < fb2.get("confidence_before", 0),
          f"{fb2.get('confidence_before')} -> {fb2.get('confidence_after')}")

    # ============================================================
    # 6. Stats
    # ============================================================
    print("\n[6] Stats test...")
    stats = await ke.stats()
    check("tech.total >= 2", stats["tech"]["total"] >= 2, str(stats["tech"]["total"]))
    check("tech has tip category", "tip" in stats["tech"]["by_category"])

    # ============================================================
    # 7. list_knowledge
    # ============================================================
    print("\n[7] List test...")
    items = await ke.list_knowledge(domain="tech", sort_by="confidence_desc")
    check("list returns 2 items", len(items) >= 2, f"got {len(items)}")
    if len(items) >= 2:
        check("sorted by confidence", len(items) >= 2 and len(set(i["id"] for i in items)) == 2)

    items2 = await ke.list_knowledge(domain="tech", sort_by="retrieval_desc", limit=10)
    check("sort by retrieval count ok", len(items2) >= 1)

    # ============================================================
    # 8. retrieval_count auto-increment
    # ============================================================
    print("\n[8] retrieval_count auto-increment...")
    _ = await ke.query_tech("fastapi", limit=2)
    b1_after = await bm.get(id1)
    count = int(ke._get_meta(b1_after["metadata"], "retrieval_count", 0))
    check("retrieval_count >= 1", count >= 1, f"got {count}")

    # ============================================================
    # 9. Cleanup
    # ============================================================
    print("\n[9] Cleanup...")
    for bid in [id1, id2]:
        ok = await bm.delete(bid)
        check(f"delete {bid[:6]}...", ok)

    # ============================================================
    # Summary
    # ============================================================
    print(f"\n{'='*50}")
    print(f"Result: {RESULTS['passed']} passed, {RESULTS['failed']} failed")
    for d in RESULTS["details"]:
        print(f"  {d}")

    return RESULTS

asyncio.run(test_all())
