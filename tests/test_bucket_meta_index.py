"""Tests for SQLite bucket_meta index (T6)."""

import json
import os
import sqlite3

import frontmatter
import pytest

from bucket_meta_index import BucketMetaIndex


@pytest.fixture
def meta_index(test_config):
    mgr_cfg = test_config
    return BucketMetaIndex(mgr_cfg["buckets_dir"], os.path.join(mgr_cfg["buckets_dir"], "archive"))


def test_schema_creates_bucket_meta_table(meta_index):
    conn = sqlite3.connect(meta_index.db_path)
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    conn.close()
    assert "bucket_meta" in tables
    assert "index_state" in tables


@pytest.mark.asyncio
async def test_create_upserts_index(bucket_mgr):
    bid = await bucket_mgr.create(
        content="indexed memory body",
        name="Indexed",
        domain=["测试"],
        tags=["alpha"],
    )
    conn = sqlite3.connect(bucket_mgr.meta_index.db_path)
    row = conn.execute(
        "SELECT bucket_id, name, domain_json, tags_json, type FROM bucket_meta WHERE bucket_id = ?",
        (bid,),
    ).fetchone()
    conn.close()
    assert row is not None
    assert row[1] == "Indexed"
    assert json.loads(row[2]) == ["测试"]
    assert json.loads(row[3]) == ["alpha"]
    assert row[4] == "dynamic"


@pytest.mark.asyncio
async def test_delete_removes_from_index(bucket_mgr):
    bid = await bucket_mgr.create(content="to delete", name="DeleteMe")
    assert bucket_mgr.meta_index is not None
    await bucket_mgr.delete(bid)
    conn = sqlite3.connect(bucket_mgr.meta_index.db_path)
    row = conn.execute(
        "SELECT 1 FROM bucket_meta WHERE bucket_id = ?", (bid,)
    ).fetchone()
    conn.close()
    assert row is None


@pytest.mark.asyncio
async def test_update_refreshes_index(bucket_mgr):
    bid = await bucket_mgr.create(content="old", name="OldName", importance=5)
    await bucket_mgr.update(bid, name="NewName", importance=8, tags=["updated"])
    conn = sqlite3.connect(bucket_mgr.meta_index.db_path)
    row = conn.execute(
        "SELECT name, importance, tags_json FROM bucket_meta WHERE bucket_id = ?",
        (bid,),
    ).fetchone()
    conn.close()
    assert row[0] == "NewName"
    assert row[1] == 8
    assert json.loads(row[2]) == ["updated"]


@pytest.mark.asyncio
async def test_list_paginated_uses_index(bucket_mgr, decay_eng):
    for i in range(5):
        await bucket_mgr.create(
            content=f"memory {i}",
            name=f"Mem{i}",
            domain=["分页"],
        )

    page = await bucket_mgr.list_paginated(
        limit=2,
        domain_filter=["分页"],
        score_fn=decay_eng.calculate_score,
    )
    assert page["total"] == 5
    assert len(page["items"]) == 2
    assert page["has_more"] is True
    assert page["next_cursor"]

    page2 = await bucket_mgr.list_paginated(
        limit=2,
        cursor=page["next_cursor"],
        domain_filter=["分页"],
        score_fn=decay_eng.calculate_score,
    )
    assert len(page2["items"]) == 2
    ids_page1 = {b["id"] for b in page["items"]}
    ids_page2 = {b["id"] for b in page2["items"]}
    assert ids_page1.isdisjoint(ids_page2)


@pytest.mark.asyncio
async def test_stale_index_rebuilds_on_list(bucket_mgr):
    bid = await bucket_mgr.create(content="stale test", name="Stale")
    fpath = bucket_mgr._find_bucket_file(bid)
    assert fpath

    post = frontmatter.load(fpath)
    post["name"] = "EditedExternally"
    with open(fpath, "w", encoding="utf-8") as f:
        f.write(frontmatter.dumps(post))

    assert bucket_mgr.meta_index.is_stale([fpath]) is True

    page = await bucket_mgr.list_paginated(limit=10)
    names = [b["metadata"]["name"] for b in page["items"]]
    assert "EditedExternally" in names
    assert bucket_mgr.meta_index.is_stale([fpath]) is False


@pytest.mark.asyncio
async def test_rebuild_meta_index_command(bucket_mgr):
    bids = []
    for i in range(3):
        bids.append(await bucket_mgr.create(content=f"x{i}", name=f"R{i}"))

    conn = sqlite3.connect(bucket_mgr.meta_index.db_path)
    conn.execute("DELETE FROM bucket_meta")
    conn.commit()
    conn.close()

    result = await bucket_mgr.rebuild_meta_index(include_archive=False)
    assert result["enabled"] is True
    assert result["rebuilt"] == 3

    conn = sqlite3.connect(bucket_mgr.meta_index.db_path)
    count = conn.execute("SELECT COUNT(*) FROM bucket_meta").fetchone()[0]
    conn.close()
    assert count == 3


@pytest.mark.asyncio
async def test_index_disabled_falls_back_to_scan(tmp_path):
    from bucket_manager import BucketManager

    buckets_dir = str(tmp_path / "buckets")
    for d in ["permanent", "dynamic", "archive", "feel"]:
        os.makedirs(os.path.join(buckets_dir, d), exist_ok=True)
    cfg = {
        "buckets_dir": buckets_dir,
        "matching": {"fuzzy_threshold": 50, "max_results": 5},
        "wikilink": {"enabled": False},
        "bucket_meta_index": {"enabled": False},
    }
    mgr = BucketManager(cfg)
    assert mgr.meta_index is None
    bid = await mgr.create(content="no index", name="Plain")
    page = await mgr.list_paginated(limit=10)
    assert page["total"] == 1
    assert page["items"][0]["id"] == bid
