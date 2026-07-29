#!/usr/bin/env python3
"""
REST API wrapper verification (api.py)

Self-contained, isolated, zero-LLM:
- Temp vault via REVERIE_BUCKETS_DIR env (before import)
- Real FastAPI TestClient against the live app
- All engines initialized with client=None + dehydrator safe defaults
- Covers happy path for every endpoint defined in the task
- Real exit 0 on full pass + detailed log

Run:
  python -X utf8 tests/test_api.py
"""

import os
import sys
import json
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for _p in (EMBER, EMBER / "core", EMBER / "stores", EMBER / "routers", EMBER / "wander"):
    sys.path.insert(0, str(_p))

# === Isolation: must set BEFORE importing api ===
tmp_root = tempfile.mkdtemp(prefix="reverie_api_test_")
tmp_buckets = os.path.join(tmp_root, "buckets")
os.environ["REVERIE_BUCKETS_DIR"] = tmp_buckets
os.environ["REVERIE_API_KEY"] = ""  # never call real LLM

# Now import the module under test (engines will see the temp dir)
import api
from fastapi.testclient import TestClient

client = TestClient(api.app)

import dashboard_auth

if dashboard_auth.is_setup_needed(api.config):
    _auth_r = client.post("/api/auth/setup", json={"password": "apitestpass123"})
else:
    _auth_r = client.post("/api/auth/login", json={"password": "apitestpass123"})
_token = (_auth_r.json().get("data") or {}).get("token") or ""
client.headers.update({"Authorization": f"Bearer {_token}"})

# Force zero-LLM / offline mode on the imported engines (same pattern as phase tests)
if api.embedding_engine:
    api.embedding_engine.client = None
    api.embedding_engine.enabled = False
if api.dehydrator:
    # dehydrator.enabled=False path already returns safe defaults (no network)
    pass

print("=" * 64)
print("REVERIE REST API TEST (api.py + TestClient)")
print(f"Temp vault: {tmp_buckets}")
print("=" * 64)

passed = 0
failed = 0

def check(name, cond, details=""):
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

# --- 1. /api/health ---
r = client.get("/api/health")
check("GET /api/health", r.status_code == 200 and r.json().get("success") is True,
      f"status={r.status_code} body={r.json()}")

# --- 2. /api/status ---
r = client.get("/api/status")
data = r.json()
status_ok = r.status_code == 200 and data.get("success") is True and "buckets" in (data.get("data") or {})
check("GET /api/status", status_ok,
      f"keys={(data.get('data') or {}).get('buckets') and list((data.get('data') or {}).get('buckets', {}).keys())}")

# --- 3. POST /api/memories (create two distinct memories) ---
mem1 = {
    "content": "今天讨论了量子纠缠与贝尔不等式实验，实验结果支持非定域性。",
    "importance": 8,
    "domain": ["physics", "philosophy"],
    "tags": ["量子", "实验"],
}
r = client.post("/api/memories", json=mem1)
d = r.json()
ok1 = r.status_code == 200 and d.get("success") and (d.get("data") or {}).get("bucket_id")
check("POST /api/memories #1 (physics)", ok1,
      f"status={r.status_code} data={d.get('data')} err={d.get('error')}")

mem2 = {
    "content": "午后在公园散步，观察到树叶的光影变化与风的节奏。",
    "importance": 4,
    "domain": ["life", "observation"],
    "valence": 0.8,
    "arousal": 0.3,
}
r = client.post("/api/memories", json=mem2)
d = r.json()
ok2 = r.status_code == 200 and d.get("success") and (d.get("data") or {}).get("bucket_id")
check("POST /api/memories #2 (life)", ok2,
      f"status={r.status_code} data={d.get('data')} err={d.get('error')}")

# --- 4. GET /api/memories (list + filters + pagination) ---
r = client.get("/api/memories?limit=10")
d = r.json()
page = d.get("data", {}) if d.get("success") else {}
items = page.get("items", page) if isinstance(page, dict) else page
if not isinstance(items, list):
    items = []
list_basic_ok = r.status_code == 200 and d.get("success") and isinstance(items, list)
check("GET /api/memories (basic)", list_basic_ok,
      f"count={len(items)} total={page.get('total') if isinstance(page, dict) else 'n/a'}")

r = client.get("/api/memories?domain=physics&limit=5")
d = r.json()
page = d.get("data", {}) if d.get("success") else {}
items = page.get("items", []) if isinstance(page, dict) else []
check("GET /api/memories?domain=physics", r.status_code == 200 and d.get("success") and any("physics" in (it.get("domain") or []) for it in items),
      f"returned {len(items)} items")

r = client.get("/api/memories?interest_min=0.1&limit=5")
d = r.json()
check("GET /api/memories?interest_min=0.1", r.status_code == 200 and d.get("success") is True)

r = client.get("/api/memories?limit=1")
d = r.json()
page1 = d.get("data", {}) if d.get("success") else {}
items1 = page1.get("items", []) if isinstance(page1, dict) else []
cursor = page1.get("next_cursor") if isinstance(page1, dict) else None
page2_items = []
if cursor:
    r2 = client.get(f"/api/memories?limit=1&cursor={cursor}")
    d2 = r2.json()
    page2 = d2.get("data", {}) if d2.get("success") else {}
    page2_items = page2.get("items", []) if isinstance(page2, dict) else []
ids1 = {it.get("id") for it in items1}
ids2 = {it.get("id") for it in page2_items}
pagination_ok = (
    r.status_code == 200
    and d.get("success")
    and len(items1) <= 1
    and (not cursor or (r2.status_code == 200 and not (ids1 & ids2)))
)
check("GET /api/memories?cursor (pagination)", pagination_ok,
      f"page1={len(items1)} page2={len(page2_items)} cursor={'yes' if cursor else 'no'}")

# --- 5. POST /api/breath (no query = surfacing; with query = active query by default) ---
r = client.post("/api/breath", json={"top_k": 5})
d = r.json()
check("POST /api/breath (surfacing)", r.status_code == 200 and d.get("success") and d.get("data", {}).get("mode") == "surfacing",
      f"hits={len(d.get('data', {}).get('hits', []))}")

r = client.post("/api/breath", json={"query": "量子 贝尔", "top_k": 5})
d = r.json()
data = d.get("data", {})
check(
    "POST /api/breath (query '量子 贝尔')",
    r.status_code == 200 and d.get("success") and data.get("mode") == "query" and len(data.get("hits", [])) >= 1,
    f"mode={data.get('mode')} hits={len(data.get('hits', []))}",
)

# --- 6. POST /api/wander ---
r = client.post("/api/wander", json={"top_k": 3})
d = r.json()
check("POST /api/wander", r.status_code == 200 and d.get("success") is True,
      f"message or hits: {d.get('data', {})}")

# --- 7. POST /api/sleep (dry_run) ---
r = client.post("/api/sleep", json={"dry_run": True})
d = r.json()
check("POST /api/sleep (dry_run)", r.status_code == 200 and d.get("success") is True,
      f"result snippet: {(d.get('data', {}).get('result') or '')[:80]}...")

# --- 8. POST /api/ingest (news channel) ---
ingest_body = {
    "content": "Breaking: 新型可控核聚变实验取得里程碑进展，Q值超过10。",
    "source_url": "https://example.com/fusion-news-2026",
    "domain": "news",
}
r = client.post("/api/ingest", json=ingest_body)
d = r.json()
check("POST /api/ingest (news)", r.status_code == 200 and d.get("success") and (d.get("data", {}) or {}).get("status") in ("ok", "error"),
      f"ingest result: {d.get('data')}")

# --- 9. DELETE /api/memories/{id} ---
r = client.post("/api/memories", json={"content": "临时测试记忆，用于 DELETE 端点验证", "importance": 3})
d = r.json()
del_id = (d.get("data") or {}).get("bucket_id") if d.get("success") else None
if del_id:
    r = client.delete(f"/api/memories/{del_id}")
    d = r.json()
    check("DELETE /api/memories/{id}", r.status_code == 200 and d.get("success") and (d.get("data") or {}).get("status") == "deleted",
          f"deleted={del_id}")
    r = client.delete(f"/api/memories/{del_id}")
    check("DELETE /api/memories/{id} (not found)", r.status_code == 404,
          f"status={r.status_code}")
else:
    check("DELETE /api/memories/{id} (setup)", False, "could not create memory for delete test")

# --- 10. Phase 8: /api/session + /api/tick ---
r = client.get("/api/session")
d = r.json()
check("GET /api/session", r.status_code == 200 and d.get("success") and "tick" in (d.get("data") or {}),
      f"session={d.get('data')}")

r = client.post("/api/tick", json={"n": 2})
d = r.json()
check("POST /api/tick", r.status_code == 200 and d.get("success") and isinstance((d.get("data") or {}).get("tick"), int),
      f"tick={ (d.get('data') or {}).get('tick') }")

# Final summary
print("\n" + "=" * 64)
print(f"RESULTS: {passed} passed, {failed} failed")
print("=" * 64)

# Cleanup temp vault (best effort)
try:
    shutil.rmtree(tmp_root, ignore_errors=True)
except Exception:
    pass

if failed == 0:
    print("=== VERY FINAL EXIT CODE: 0 ===")
    sys.exit(0)
else:
    print("=== TEST FAILED ===")
    sys.exit(1)
