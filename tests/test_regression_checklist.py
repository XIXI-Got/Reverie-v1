#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Full regression checklist (#10) against EXECUTION_PLAN.md appendix.

Isolated temp vault, zero LLM network. Covers auth, memories, breath/query/cards,
network/wander/spread/bridges, maintenance, import chain atomic write, secrets/.env,
and Ember-scoped dead-code grep.

Run:
  python -X utf8 tests/test_regression_checklist.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for p in (EMBER, EMBER / "core", EMBER / "stores", EMBER / "routers"):
    sys.path.insert(0, str(p))

tmp_root = tempfile.mkdtemp(prefix="reverie_regression_")
tmp_buckets = os.path.join(tmp_root, "buckets")
tmp_config = os.path.join(tmp_root, "config.ember.yaml")
tmp_env = os.path.join(tmp_root, ".env")
os.makedirs(tmp_buckets, exist_ok=True)
Path(tmp_config).write_text(
    "buckets_dir: buckets\n"
    "dehydration:\n  model: test-model\n  base_url: http://localhost\n"
    "embedding:\n  enabled: false\n  model: test-embed\n",
    encoding="utf-8",
)
os.environ.update({
    "REVERIE_BUCKETS_DIR": tmp_buckets,
    "EMBER_CONFIG": tmp_config,
    "REVERIE_CONFIG": tmp_config,
    "REVERIE_API_KEY": "",
    "REVERIE_EMBEDDING_API_KEY": "",
})

import api  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

if api.embedding_engine:
    api.embedding_engine.client = None
    api.embedding_engine.enabled = False
if getattr(api, "ember_embedding", None):
    try:
        api.ember_embedding.enabled = False
        api.ember_embedding.client = None
    except Exception:
        pass

passed = failed = 0
results: list[tuple[str, bool, str]] = []


def check(section: str, name: str, cond: bool, details: str = "") -> None:
    global passed, failed
    label = f"[{section}] {name}"
    if cond:
        print(f"[PASS] {label}")
        if details:
            print(f"       {details}")
        passed += 1
        results.append((label, True, details))
    else:
        print(f"[FAIL] {label}")
        if details:
            print(f"       {details}")
        failed += 1
        results.append((label, False, details))


def auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def main() -> int:
    print("=" * 64)
    print("REGRESSION CHECKLIST (#10)")
    print(f"Temp vault: {tmp_buckets}")
    print("=" * 64)

    # --- 1. first-install auth ---
    setup = TestClient(api.app)
    r = setup.post("/api/auth/setup", json={"password": "regpass123"})
    check("auth", "setup", r.status_code == 200, str(r.status_code))
    token = (r.json().get("data") or {}).get("token") or ""
    if not token:
        login = setup.post("/api/auth/login", json={"password": "regpass123"})
        token = (login.json().get("data") or {}).get("token") or ""
        check("auth", "login after setup", login.status_code == 200 and bool(token))
    else:
        check("auth", "setup returns token", bool(token))

    # --- probes after setup (this-round) ---
    anon = TestClient(api.app)
    check("probe", "GET /api/health", anon.get("/api/health").status_code == 200)
    r = anon.get("/api/ready")
    check("probe", "GET /api/ready", r.status_code == 200 and r.json().get("success") is True, str(r.status_code))
    check("probe", "GET /api/status anon 401", anon.get("/api/status").status_code == 401)
    check("probe", "GET /api/config anon 200", anon.get("/api/config").status_code == 200)

    h = auth_headers(token)
    client = TestClient(api.app)

    r = client.get("/api/auth/status", headers=h)
    check("auth", "status authenticated", r.status_code == 200 and (r.json().get("data") or {}).get("authenticated") is True)

    r = client.post("/api/auth/change-password", headers=h, json={"current": "regpass123", "new": "regpass456"})
    check("auth", "change-password", r.status_code == 200, str(r.status_code) + str(r.json())[:120])
    token2 = (r.json().get("data") or {}).get("token") or token
    h2 = auth_headers(token2)

    r = client.post("/api/auth/logout", headers=h2)
    check("auth", "logout", r.status_code == 200)

    r = client.post("/api/auth/login", json={"password": "regpass456"})
    check("auth", "re-login new password", r.status_code == 200)
    token = (r.json().get("data") or {}).get("token") or ""
    h = auth_headers(token)

    # --- secrets / .env (this-round) ---
    import env_config
    real_env = env_config.project_env_path
    env_config.project_env_path = lambda: tmp_env
    r = client.post(
        "/api/config",
        headers=h,
        json={"dehydration": {"api_key": "sk-reg-secret", "model": "test-model"}},
    )
    env_config.project_env_path = real_env
    check("secrets", "POST /api/config", r.status_code == 200)
    yaml_text = Path(tmp_config).read_text(encoding="utf-8")
    check("secrets", "yaml has no api_key", "sk-reg-secret" not in yaml_text)
    env_text = Path(tmp_env).read_text(encoding="utf-8") if Path(tmp_env).is_file() else ""
    check("secrets", "key in .env", "REVERIE_API_KEY=sk-reg-secret" in env_text.replace('"', ""))

    # --- memories / hold-like create ---
    r = client.post(
        "/api/memories",
        headers=h,
        json={"content": "Regression memory: coffee and writing rhythm.", "importance": 6, "domain": ["life"]},
    )
    d = r.json()
    bucket_id = ((d.get("data") or {}).get("bucket_id") or (d.get("data") or {}).get("id") or "")
    check("memories", "POST create", r.status_code == 200 and d.get("success") and bool(bucket_id), str(d)[:160])

    r = client.get("/api/memories?limit=5", headers=h)
    check("memories", "GET list", r.status_code == 200 and r.json().get("success"))

    r = client.get("/api/status", headers=h)
    check("status", "GET with auth", r.status_code == 200 and "buckets" in (r.json().get("data") or {}))

    # --- chat conversation shell (no LLM stream required) ---
    r = client.post("/api/conversations", headers=h, json={"title": "reg-chat"})
    conv = (r.json().get("data") or {})
    conv_id = conv.get("id") or conv.get("conversation_id") or ""
    check("chat", "create conversation", r.status_code == 200 and bool(conv_id), str(r.json())[:160])
    r = client.get("/api/conversations", headers=h)
    check("chat", "list conversations", r.status_code == 200 and r.json().get("success"))

    # --- import chain (atomic write path, no slice LLM) ---
    sample = (
        "---\n"
        "[我] Hello there, this is a regression import.\n"
        "[助手] Nice to meet you.\n"
        "---\n"
        "[我] Remember the coffee shop near the river.\n"
        "[助手] Noted about the coffee shop.\n"
        "---\n"
        "[我] Third round about writing.\n"
        "[助手] Got it.\n"
    )
    r = client.post(
        "/api/import/conversation",
        headers=h,
        json={"text": sample, "title": "reg-import", "apply_slice": False},
    )
    imp = r.json()
    chain_id = ((imp.get("data") or {}).get("chain_id") or "")
    check("import", "import without slice", r.status_code == 200 and imp.get("success"), str(imp)[:200])
    if chain_id:
        chain_path = Path(tmp_buckets) / "chains" / f"{chain_id}.json"
        ok_json = False
        if chain_path.is_file():
            try:
                data = json.loads(chain_path.read_text(encoding="utf-8"))
                ok_json = data.get("id") == chain_id
            except json.JSONDecodeError:
                ok_json = False
        check("import", "chain atomic JSON on disk", ok_json, str(chain_path))
    else:
        check("import", "chain atomic JSON on disk", False, "no chain_id")

    # --- retrieval ---
    r = client.post("/api/breath", headers=h, json={"top_k": 5})
    mode = (r.json().get("data") or {}).get("mode")
    check("breath", "surfacing", r.status_code == 200 and r.json().get("success"), f"mode={mode}")

    r = client.post("/api/breath", headers=h, json={"query": "coffee", "top_k": 5})
    mode = (r.json().get("data") or {}).get("mode")
    check("breath", "query/active", r.status_code == 200 and r.json().get("success"), f"mode={mode}")

    r = client.post("/api/breath", headers=h, json={"query": "coffee", "use_cognitive": True, "top_k": 5})
    check("breath", "cognitive flag", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.get("/api/query?keyword=coffee&limit=5", headers=h)
    if r.status_code >= 400:
        r = client.post("/api/query", headers=h, json={"keyword": "coffee", "limit": 5})
    check("query", "/api/query", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.get("/api/cards/search?q=coffee&limit=5", headers=h)
    check("cards", "/api/cards/search", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.get("/api/cards?limit=5", headers=h)
    check("cards", "GET /api/cards", r.status_code == 200 and r.json().get("success"))

    # --- graph ---
    r = client.get("/api/network", headers=h)
    check("graph", "GET /api/network", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.post("/api/wander", headers=h, json={"top_k": 3})
    check("graph", "POST /api/wander", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.post("/api/spread", headers=h, json={"seed": bucket_id or "", "top_k": 3} if bucket_id else {"top_k": 3})
    check("graph", "POST /api/spread", r.status_code == 200, str(r.status_code) + str(r.json())[:120])

    r = client.post("/api/sleep/bridges", headers=h, json={"top_k": 3})
    check("graph", "POST /api/sleep/bridges", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    # --- maintenance ---
    r = client.post("/api/dedup", headers=h, json={"dry_run": True})
    check("maint", "dedup dry_run", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.post("/api/sleep", headers=h, json={"dry_run": True})
    check("maint", "sleep dry_run", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.get("/api/integrity", headers=h)
    check("maint", "integrity", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.post("/api/maintenance/reset-chains", headers=h, json={})
    check("maint", "reset-chains requires confirm", r.status_code == 400)

    # --- dual-entry hold consistency via MemoryService (same code path as MCP after E1) ---
    try:
        ms = getattr(api, "memory_service", None)
        if ms is None:
            check("dual", "memory_service present", False, "api.memory_service missing")
        else:
            # Two identical holds should merge/dedup consistently
            import asyncio

            async def _two_holds():
                a = await ms.hold_data("dual-entry hold probe unique xyzzy", importance=5)
                b = await ms.hold_data("dual-entry hold probe unique xyzzy", importance=5)
                return a, b

            try:
                a, b = asyncio.run(_two_holds())
            except RuntimeError:
                loop = asyncio.new_event_loop()
                try:
                    a, b = loop.run_until_complete(_two_holds())
                finally:
                    loop.close()
            ok = isinstance(a, dict) and isinstance(b, dict) and a.get("mode") != "error" and b.get("mode") != "error"
            check("dual", "MemoryService.hold_data twice", ok, f"a={a!r} b={b!r}"[:200])
    except Exception as e:
        check("dual", "MemoryService.hold_data twice", False, repr(e))

    # --- grep dead refs in Ember only ---
    patterns = {
        "SummaryCard": re.compile(r"\bSummaryCard\b"),
        "summary_store": re.compile(r"\bsummary_store\b"),
        "config.cognitive.yaml": re.compile(r"config\.cognitive\.yaml"),
        "core/card_store": re.compile(r"core[/\\]card_store"),
    }
    skip_parts = {"EXECUTION_PLAN", "__pycache__", "frontend/node_modules", "frontend/dist"}
    hits: dict[str, list[str]] = {k: [] for k in patterns}
    for path in EMBER.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".py", ".ts", ".tsx", ".js", ".jsx", ".md", ".yaml", ".yml"}:
            continue
        rel = path.relative_to(EMBER).as_posix()
        if any(s in rel for s in skip_parts):
            continue
        if "EXECUTION_PLAN" in path.name:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for name, rx in patterns.items():
            if rx.search(text):
                # allow comment-only mentions in import_batch profile docstring? still count
                hits[name].append(rel)
    for name, files in hits.items():
        if name == "SummaryCard" and files:
            code_hits = []
            for rel in files:
                body = (EMBER / rel).read_text(encoding="utf-8", errors="ignore")
                for i, line in enumerate(body.splitlines(), 1):
                    s = line.lstrip()
                    if "SummaryCard" not in line:
                        continue
                    if s.startswith("#"):
                        continue
                    if "SummaryCard-like" in line or "Context profile" in line or "→" in line or "->" in line:
                        continue
                    code_hits.append(f"{rel}:{i}")
            check(
                "grep",
                "zero SummaryCard runtime code",
                len(code_hits) == 0,
                ", ".join(code_hits[:5]) or ("comment-only in " + ",".join(files)),
            )
        else:
            check("grep", f"zero {name} in Ember runtime", len(files) == 0, ", ".join(files[:5]) or "clean")

    print("=" * 64)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 64)

    # Section rollup for checklist mapping
    sections = {}
    for label, ok, _ in results:
        sec = label.split("]", 1)[0].lstrip("[")
        sections.setdefault(sec, []).append(ok)
    print("Section rollup:")
    for sec, oks in sections.items():
        status = "OK" if all(oks) else "FAIL"
        print(f"  {sec}: {sum(oks)}/{len(oks)} {status}")

    try:
        shutil.rmtree(tmp_root)
    except OSError:
        pass
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
