#!/usr/bin/env python3

"""

Import pipeline tests (no LLM for short-chain / parse paths).



Run:

  python -X utf8 tests/test_import_pipeline.py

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





from import_conversation import (

    ImportConversationPipeline,

    merge_turns_into_rounds,

    parse_deepseek_chat,

    rounds_to_chain_nodes,

)

from chain_store import ChainStore

from utils import load_config





SAMPLE = """---

[我] 你好

[助手] 你好呀

---

[我] 记得上次说的项目吗

[助手] 记得，接口设计那段

---

[我] 继续

[助手] 好，接着说

---

[我] 第四轮

[助手] 收到

---

[我] 第五轮

[助手] 第五轮回复

---

[我] 第六轮

[助手] 第六轮回复

"""





print("=" * 64)

print("IMPORT PIPELINE TESTS")

print("=" * 64)



turns = parse_deepseek_chat(SAMPLE)

check("parse_deepseek_chat", len(turns) >= 10, f"turns={len(turns)}")



rounds = merge_turns_into_rounds(turns)

check("merge_turns_into_rounds", len(rounds) == 6, f"rounds={len(rounds)}")



nodes = rounds_to_chain_nodes(rounds)

check("rounds_to_chain_nodes", len(nodes) == 6 and nodes[0]["index"] == 1, f"nodes={len(nodes)}")



with tempfile.TemporaryDirectory() as tmp:

    os.environ["REVERIE_BUCKETS_DIR"] = tmp

    cfg = load_config()

    cfg["buckets_dir"] = tmp

    cfg["import"] = {"keep_recent_turns": 5, "slice_if_turns_gt": 5}



    pipeline = ImportConversationPipeline(cfg)



    async def short_import() -> dict:

        short_text = """---

[我] 你好

[助手] 你好

---

[我] 再见

[助手] 再见

"""

        return await pipeline.import_text(short_text, apply_slice=False)



    short_result = asyncio.run(short_import())

    check(

        "short import → storage_mode full",

        short_result.get("storage_mode") == "full"

        and short_result.get("needs_slice") is False

        and short_result.get("turn_count") == 2,

        str(short_result),

    )



    async def long_import_no_slice() -> dict:

        return await pipeline.import_text(SAMPLE, apply_slice=False)



    long_result = asyncio.run(long_import_no_slice())

    check(

        "long import (6 rounds) flags needs_slice",

        long_result.get("needs_slice") is True

        and long_result.get("storage_mode") == "slice_pending"

        and long_result.get("turn_count") == 6,

        str({k: long_result.get(k) for k in ("turn_count", "needs_slice", "storage_mode")}),

    )



    chain = ChainStore(cfg).get(long_result["chain_id"]) or {}

    imp = chain.get("import_meta") or {}

    check(

        "chain import_meta context_tail_from_node",

        imp.get("context_tail_from_node") == 2,

        str(imp),

    )



    # API route smoke (TestClient)

    import api

    import dashboard_auth

    from fastapi.testclient import TestClient



    client = TestClient(api.app)

    if dashboard_auth.is_setup_needed(api.config):

        auth_r = client.post("/api/auth/setup", json={"password": "importpass123"})

    else:

        auth_r = client.post("/api/auth/login", json={"password": "importpass123"})

    token = (auth_r.json().get("data") or {}).get("token") or ""

    headers = {"Authorization": f"Bearer {token}"}



    r = client.post(

        "/api/import/conversation",

        headers=headers,

        json={"text": SAMPLE, "apply_slice": False},

    )

    body = r.json()

    check(

        "POST /api/import/conversation",

        r.status_code == 200 and body.get("success") is True,

        f"status={r.status_code}",

    )

    data = body.get("data") or {}

    check(

        "import API does not return conversation_id",

        "conversation_id" not in data and "id" not in data,

        str(list(data.keys())[:8]),

    )



    r2 = client.get("/api/memory-chains", headers=headers)

    chains_body = r2.json()

    chains = (chains_body.get("data") or {}).get("chains") or []

    check("GET /api/memory-chains", r2.status_code == 200 and len(chains) >= 1, f"count={len(chains)}")



print("=" * 64)

print(f"RESULT: {passed} passed, {failed} failed")

print("=" * 64)

sys.exit(1 if failed else 0)

