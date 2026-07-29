#!/usr/bin/env python3
"""
Live chain default memory group binding tests.

Run:
  python -X utf8 tests/test_live_chain_group.py
"""

from __future__ import annotations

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
print("LIVE CHAIN DEFAULT GROUP TESTS")
print("=" * 64)

with tempfile.TemporaryDirectory() as tmp:
    os.environ["REVERIE_BUCKETS_DIR"] = tmp

    from utils import load_config
    from live_chain import LiveChainStore, chain_id_for_conv
    from memory_group_store import (
        DEFAULT_LIVE_GROUP_ID,
        DEFAULT_LIVE_GROUP_LABEL,
        MemoryGroupStore,
        ensure_default_live_group,
    )
    from chain_store import ChainStore
    import dashboard_auth
    import api
    from fastapi.testclient import TestClient

    cfg = load_config()
    cfg["buckets_dir"] = tmp

    lc = LiveChainStore(cfg)
    groups = MemoryGroupStore(cfg)

    conv_id = "acceptconv001"
    chain_id = lc.ensure_chain(conv_id, title="测试会话")
    live_group = groups.get(DEFAULT_LIVE_GROUP_ID)

    check(
        "ensure_chain without group binds default live group",
        live_group is not None and chain_id in (live_group.get("chain_ids") or []),
        f"chain={chain_id} group={live_group}",
    )

    chain = ChainStore(cfg).get(chain_id) or {}
    check(
        "chain stores default memory_group_id",
        chain.get("memory_group_id") == DEFAULT_LIVE_GROUP_ID,
        str(chain.get("memory_group")),
    )

    import_gid = groups.create("导入组测试", source_kind="import").get("id")
    conv_import = "acceptconv002"
    import_chain_id = lc.ensure_chain(
        conv_import,
        title="导入会话",
        memory_group_id=import_gid,
    )
    import_group = groups.get(import_gid) or {}
    live_after_import = groups.get(DEFAULT_LIVE_GROUP_ID) or {}

    check(
        "import-scoped chain registers to import group",
        import_chain_id in (import_group.get("chain_ids") or []),
        f"import_group={import_group.get('chain_ids')}",
    )
    check(
        "import-scoped chain not registered to live group",
        import_chain_id not in (live_after_import.get("chain_ids") or []),
        f"live_group={live_after_import.get('chain_ids')}",
    )

    mcp_conv = "mcpconv001"
    mcp_chain_id = chain_id_for_conv(mcp_conv)
    lc.ensure_chain(mcp_conv)
    lc.append_turn(mcp_conv, "你好", "你好呀")
    live_group_mcp = groups.get(DEFAULT_LIVE_GROUP_ID) or {}
    check(
        "direct ensure_chain (MCP/REST path) lands in local group",
        mcp_chain_id in (live_group_mcp.get("chain_ids") or []),
        f"chain_ids={live_group_mcp.get('chain_ids')}",
    )

    default_doc = ensure_default_live_group(groups)
    check(
        "ensure_default_live_group uses local label",
        default_doc.get("label") == DEFAULT_LIVE_GROUP_LABEL,
        str(default_doc.get("label")),
    )

    client = TestClient(api.app)
    if not dashboard_auth.is_setup_needed(api.config):
        session = dashboard_auth.create_session(api.config)
        client.cookies.set(dashboard_auth.SESSION_COOKIE, session)

    r = client.post("/api/conversations", json={})
    blank_conv = (r.json().get("data") or {}) if r.status_code == 200 else {}
    blank_id = blank_conv.get("id")
    if blank_id:
        cid = chain_id_for_conv(blank_id)
        lc_api = LiveChainStore(cfg)
        lc_api.ensure_chain(blank_id, memory_group_id=None)
        live_api = MemoryGroupStore(cfg).get(DEFAULT_LIVE_GROUP_ID) or {}
        check(
            "REST blank conversation chain registers to live group",
            cid in (live_api.get("chain_ids") or []),
            f"conv={blank_id} chain={cid}",
        )
        client.delete(f"/api/conversations/{blank_id}")

print("=" * 64)
print(f"RESULT: {passed} passed, {failed} failed")
print("=" * 64)
sys.exit(1 if failed else 0)
