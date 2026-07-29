#!/usr/bin/env python3

"""

Memory group + conversation scope tests.



Run:

  python -X utf8 tests/test_memory_group.py

"""



from __future__ import annotations



import asyncio

import os

import sys

import tempfile

from pathlib import Path



ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for _p in (EMBER, EMBER / "core", EMBER / "stores", EMBER / "routers", EMBER / "wander"):
    sys.path.insert(0, str(_p))
passed = 0

failed = 0





def check(name: str, cond: bool, details: str = "") -> None:

    global passed, failed

    if cond:

        print(f"[PASS] {name}")

        if details:

            print(f"       {details}")

        passed += 1

    else:

        print(f"[FAIL] {name}")

        if details:

            print(f"       {details}")

        failed += 1





print("=" * 64)

print("MEMORY GROUP + SCOPE TESTS")

print("=" * 64)



with tempfile.TemporaryDirectory() as tmp:

    os.environ["REVERIE_BUCKETS_DIR"] = tmp

    from utils import load_config

    from import_conversation import ImportConversationPipeline

    from memory_group_store import MemoryGroupStore

    from memory_scope import card_in_scope, scope_group_ids_from_conv

    from card_store import CardStore

    from chain_store import ChainStore

    import api

    import dashboard_auth

    from fastapi.testclient import TestClient



    cfg = load_config()

    cfg["buckets_dir"] = tmp

    cfg["import"] = {"keep_recent_turns": 5, "slice_if_turns_gt": 99}



    pipeline = ImportConversationPipeline(cfg)

    text = """---

[我] 你好

[助手] 你好

---

[我] 再见

[助手] 再见

"""

    result = asyncio.run(

        pipeline.import_text(

            text,

            memory_group_label="测试组A",

            source_ref="sample.txt",

            apply_slice=False,

        )

    )

    gid = result.get("memory_group_id")

    chain_id = result.get("chain_id")

    check("import assigns memory_group", bool(gid), f"group={gid} chain={chain_id}")



    group_store = MemoryGroupStore(cfg)

    group_doc = group_store.get(gid)

    check(

        "group index lists chain",

        group_doc is not None and chain_id in (group_doc.get("chain_ids") or []),

        str(group_doc),

    )



    chain = ChainStore(cfg).get(chain_id) or {}

    check(

        "chain stores memory_group",

        (chain.get("memory_group") or {}).get("id") == gid,

        str(chain.get("memory_group")),

    )



    # Manual card with group id for scope filter test

    card_store = CardStore(cfg)

    card_store.save({

        "id": "cardscope01",

        "chain_id": chain_id,

        "memory_group_id": gid,

        "segment_group": f"{chain_id}:test",

        "segment_index": 1,

        "segment_total": 1,

        "node_start": 1,

        "node_end": 1,

        "node_order": [1],

        "title": "scope test card",

        "summary": "之前聊过关于测试",

        "excerpt": "hello",

        "category": "个人记忆",

        "topic_labels": ["测试"],

        "timeline_order": 1,

    })

    other_gid = group_store.create("其他组", source_kind="test").get("id")

    card_store.save({

        "id": "cardscope02",

        "chain_id": chain_id,

        "memory_group_id": other_gid,

        "segment_group": f"{chain_id}:other",

        "segment_index": 1,

        "segment_total": 1,

        "node_start": 1,

        "node_end": 1,

        "node_order": [1],

        "title": "other group card",

        "summary": "其他组",

        "excerpt": "other",

        "category": "观点讨论",

        "topic_labels": ["其他"],

        "timeline_order": 2,

    })



    from card_surfacing import CardSurfacing



    sf = CardSurfacing(cfg)

    all_hits = sf.matching_cards("测试")

    sf_scoped = CardSurfacing({

        **cfg,

        "surfacing_session": {"memory_scope": {"group_ids": [gid]}},

    })

    scoped_hits = sf_scoped.matching_cards("测试")

    scoped_ids = {h[1].get("id") for h in scoped_hits}

    check(

        "surfacing respects memory_scope",

        "cardscope01" in scoped_ids and "cardscope02" not in scoped_ids,

        f"scoped={scoped_ids} all={len(all_hits)}",

    )



    client = TestClient(api.app)

    if dashboard_auth.is_setup_needed(api.config):

        auth_r = client.post("/api/auth/setup", json={"password": "grouppass123"})

    else:

        auth_r = client.post("/api/auth/login", json={"password": "grouppass123"})

    token = (auth_r.json().get("data") or {}).get("token") or ""

    client.headers.update({"Authorization": f"Bearer {token}"})



    r = client.post("/api/conversations", json={})

    blank_conv = (r.json().get("data") or {}) if r.status_code == 200 else {}

    check(

        "blank conversation gets default live group",

        r.status_code == 200

        and bool((blank_conv.get("memory_scope") or {}).get("group_ids")),

        f"status={r.status_code} scope={blank_conv.get('memory_scope')}",

    )

    if blank_conv.get("id"):

        client.delete(f"/api/conversations/{blank_conv['id']}")



    r = client.post("/api/conversations", json={"memory_group_ids": [gid]})

    conv = (r.json().get("data") or {}) if r.status_code == 200 else {}

    check(

        "conversation stores memory_scope",

        r.status_code == 200

        and (conv.get("memory_scope") or {}).get("group_ids") == [gid],

        str(conv.get("memory_scope")),

    )



    seg_groups = [f"{chain_id}:test"]

    r2 = client.post(

        "/api/conversations",

        json={"segment_groups": seg_groups},

    )

    conv2 = (r2.json().get("data") or {}) if r2.status_code == 200 else {}

    check(

        "seeded conversation inherits group from segment",

        r2.status_code == 200

        and gid in ((conv2.get("memory_scope") or {}).get("group_ids") or []),

        str(conv2.get("memory_scope")),

    )

    if conv2.get("id"):

        client.delete(f"/api/conversations/{conv2['id']}")

    if conv.get("id"):

        client.delete(f"/api/conversations/{conv['id']}")



    r3 = client.get("/api/memory-groups")

    groups = (r3.json().get("data") or {}).get("groups") or []

    check("GET /api/memory-groups", r3.status_code == 200 and len(groups) >= 1, f"count={len(groups)}")



    r4 = client.get(f"/api/memory-chains?group_id={gid}")

    chains = (r4.json().get("data") or {}).get("chains") or []

    check(

        "GET /api/memory-chains?group_id=",

        r4.status_code == 200 and any(c.get("id") == chain_id for c in chains),

        f"count={len(chains)}",

    )



print("=" * 64)

print(f"RESULT: {passed} passed, {failed} failed")

print("=" * 64)

sys.exit(1 if failed else 0)

