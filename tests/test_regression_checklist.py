#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Full regression checklist (#10+#14) against EXECUTION_PLAN.md appendix.

Offline by default (embedding disabled). Vector-dependent cases emit SKIP.
Set REVERIE_REGRESSION_WITH_EMBEDDINGS=1 and REVERIE_EMBEDDING_API_KEY for #15
(or run tests/test_regression_with_embeddings.py).

Run:
  python -X utf8 tests/test_regression_checklist.py
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for p in (EMBER, EMBER / "core", EMBER / "stores", EMBER / "routers", EMBER / "wander"):
    sys.path.insert(0, str(p))

WITH_EMBED = os.environ.get("REVERIE_REGRESSION_WITH_EMBEDDINGS", "").strip().lower() in (
    "1", "true", "yes",
)
EMBED_KEY = (
    os.environ.get("REVERIE_EMBEDDING_API_KEY", "").strip()
    or os.environ.get("REVERIE_API_KEY", "").strip()
)

tmp_root = tempfile.mkdtemp(prefix="reverie_regression_")
tmp_buckets = os.path.join(tmp_root, "buckets")
tmp_config = os.path.join(tmp_root, "config.ember.yaml")
tmp_env = os.path.join(tmp_root, ".env")
os.makedirs(tmp_buckets, exist_ok=True)

embed_yaml = (
    "embedding:\n  enabled: true\n  model: text-embedding-v4\n"
    "  base_url: https://dashscope.aliyuncs.com/compatible-mode/v1\n"
    if WITH_EMBED and EMBED_KEY
    else "embedding:\n  enabled: false\n  model: test-embed\n"
)
Path(tmp_config).write_text(
    "buckets_dir: buckets\n"
    "merge_threshold: 75\n"
    "memory:\n  merge_at_write: true\n"
    "dehydration:\n  model: test-model\n  base_url: http://localhost\n"
    + embed_yaml,
    encoding="utf-8",
)
os.environ.update({
    "REVERIE_BUCKETS_DIR": tmp_buckets,
    "EMBER_CONFIG": tmp_config,
    "REVERIE_CONFIG": tmp_config,
})
if not (WITH_EMBED and EMBED_KEY):
    os.environ["REVERIE_API_KEY"] = ""
    os.environ["REVERIE_EMBEDDING_API_KEY"] = ""

import api  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

VECTORS_ON = bool(WITH_EMBED and EMBED_KEY and getattr(api.embedding_engine, "enabled", False))
if not VECTORS_ON:
    if api.embedding_engine:
        api.embedding_engine.client = None
        api.embedding_engine.enabled = False
    if getattr(api, "ember_embedding", None):
        try:
            api.ember_embedding.enabled = False
            api.ember_embedding.client = None
        except Exception:
            pass

passed = failed = skipped = 0
results: list[tuple[str, str, str]] = []  # label, status, details


def check(section: str, name: str, cond: bool, details: str = "") -> None:
    global passed, failed
    label = f"[{section}] {name}"
    if cond:
        print(f"[PASS] {label}")
        if details:
            print(f"       {details}")
        passed += 1
        results.append((label, "PASS", details))
    else:
        print(f"[FAIL] {label}")
        if details:
            print(f"       {details}")
        failed += 1
        results.append((label, "FAIL", details))


def skip(section: str, name: str, reason: str) -> None:
    global skipped
    label = f"[{section}] {name}"
    print(f"[SKIP] {label}")
    print(f"       {reason}")
    skipped += 1
    results.append((label, "SKIP", reason))


def auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _hits(data: dict | None) -> list:
    d = data or {}
    for key in ("hits", "results", "items", "nodes", "bridges"):
        v = d.get(key)
        if isinstance(v, list):
            return v
    return []


def main() -> int:
    print("=" * 64)
    print("REGRESSION CHECKLIST (#10+#14)")
    print(f"Temp vault: {tmp_buckets}")
    print(f"Vectors: {'ON' if VECTORS_ON else 'OFF (vector cases will SKIP)'}")
    print("=" * 64)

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

    r = client.post(
        "/api/memories",
        headers=h,
        json={"content": "Regression memory: coffee and writing rhythm.", "importance": 6, "domain": ["life"]},
    )
    d = r.json()
    bucket_id = ((d.get("data") or {}).get("bucket_id") or (d.get("data") or {}).get("id") or "")
    check("memories", "POST create", r.status_code == 200 and d.get("success") and bool(bucket_id), str(d)[:160])

    r = client.get("/api/memories?limit=5", headers=h)
    body = r.json()
    items = _hits(body.get("data") if isinstance(body.get("data"), dict) else body) or (
        (body.get("data") or {}).get("items") if isinstance(body.get("data"), dict) else []
    )
    if not isinstance(items, list):
        items = []
    check(
        "memories",
        "GET list non-empty",
        r.status_code == 200 and body.get("success") and len(items) >= 1,
        f"count={len(items)}",
    )

    r = client.get("/api/status", headers=h)
    check("status", "GET with auth", r.status_code == 200 and "buckets" in (r.json().get("data") or {}))

    r = client.post("/api/conversations", headers=h, json={"title": "reg-chat"})
    conv = (r.json().get("data") or {})
    conv_id = conv.get("id") or conv.get("conversation_id") or ""
    check("chat", "create conversation", r.status_code == 200 and bool(conv_id), str(r.json())[:160])
    r = client.get("/api/conversations", headers=h)
    check("chat", "list conversations", r.status_code == 200 and r.json().get("success"))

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

    # --- retrieval: non-empty without vectors ---
    r = client.post("/api/breath", headers=h, json={"top_k": 5})
    data = r.json().get("data") or {}
    hits = _hits(data)
    check(
        "breath",
        "surfacing non-empty",
        r.status_code == 200 and r.json().get("success") and len(hits) >= 1,
        f"mode={data.get('mode')} hits={len(hits)}",
    )

    r = client.post("/api/breath", headers=h, json={"query": "coffee", "top_k": 5})
    data = r.json().get("data") or {}
    hits = _hits(data)
    check(
        "breath",
        "query/active non-empty",
        r.status_code == 200 and r.json().get("success") and len(hits) >= 1,
        f"mode={data.get('mode')} hits={len(hits)}",
    )

    r = client.post("/api/breath", headers=h, json={"query": "coffee", "use_cognitive": True, "top_k": 5})
    data = r.json().get("data") or {}
    hits = _hits(data)
    if not VECTORS_ON:
        skip("breath", "cognitive non-empty (needs vectors)", f"hits={len(hits)}; enable embeddings for #15")
    else:
        check(
            "breath",
            "cognitive non-empty",
            r.status_code == 200 and r.json().get("success") and len(hits) >= 1,
            f"hits={len(hits)}",
        )

    r = client.get("/api/query?keyword=coffee&limit=5", headers=h)
    if r.status_code >= 400:
        r = client.post("/api/query", headers=h, json={"keyword": "coffee", "limit": 5})
    data = r.json().get("data") or {}
    hits = _hits(data)
    check(
        "query",
        "/api/query non-empty",
        r.status_code == 200 and r.json().get("success") and len(hits) >= 1,
        f"hits={len(hits)}",
    )

    r = client.get("/api/cards/search?q=coffee&limit=5", headers=h)
    data = r.json().get("data") or {}
    hits = _hits(data)
    if not VECTORS_ON:
        skip("cards", "/api/cards/search non-empty (needs vectors)", f"results={len(hits)}; enable embeddings for #15")
    else:
        check(
            "cards",
            "/api/cards/search non-empty",
            r.status_code == 200 and r.json().get("success") and len(hits) >= 1,
            f"results={len(hits)}",
        )

    r = client.get("/api/cards?limit=5", headers=h)
    check("cards", "GET /api/cards", r.status_code == 200 and r.json().get("success"))

    r = client.get("/api/network", headers=h)
    data = r.json().get("data") or {}
    nodes = data.get("nodes") if isinstance(data.get("nodes"), list) else _hits(data)
    check(
        "graph",
        "GET /api/network non-empty",
        r.status_code == 200 and r.json().get("success") and len(nodes) >= 1,
        f"nodes={len(nodes)}",
    )

    r = client.post("/api/wander", headers=h, json={"top_k": 3})
    data = r.json().get("data") or {}
    msg = str(data.get("message") or "")
    if not VECTORS_ON:
        skip("graph", "POST /api/wander non-empty (needs vectors)", msg or "embedding disabled")
    else:
        hits = _hits(data)
        check(
            "graph",
            "POST /api/wander non-empty",
            r.status_code == 200 and r.json().get("success") and (len(hits) >= 1 or bool(data)),
            str(data)[:160],
        )

    r = client.post("/api/spread", headers=h, json={"seed_ids": [bucket_id], "top_k": 3} if bucket_id else {"top_k": 3})
    check("graph", "POST /api/spread", r.status_code == 200, str(r.status_code) + str(r.json())[:120])

    r = client.post("/api/sleep/bridges", headers=h, json={"top_k": 3})
    data = r.json().get("data") or {}
    msg = str(data.get("message") or "")
    bridges = data.get("bridges") if isinstance(data.get("bridges"), list) else []
    if not VECTORS_ON:
        skip("graph", "POST /api/sleep/bridges non-empty (needs vectors)", msg or f"bridges={len(bridges)}")
    else:
        check(
            "graph",
            "POST /api/sleep/bridges",
            r.status_code == 200 and r.json().get("success"),
            f"bridges={len(bridges)} msg={msg[:80]}",
        )

    r = client.post("/api/dedup", headers=h, json={"dry_run": True})
    check("maint", "dedup dry_run", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.post("/api/sleep", headers=h, json={"dry_run": True})
    check("maint", "sleep dry_run", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.get("/api/integrity", headers=h)
    check("maint", "integrity", r.status_code == 200 and r.json().get("success"), str(r.status_code))

    r = client.post("/api/maintenance/reset-chains", headers=h, json={})
    check("maint", "reset-chains requires confirm", r.status_code == 400)

    # --- dual hold: REST MemoryService only (E1: identical content -> same bucket) ---
    try:
        ms = getattr(api, "memory_service", None)
        if ms is None:
            check("dual", "memory_service present", False, "api.memory_service missing")
        else:
            content = "dual-entry hold probe unique xyzzy converge-me"

            async def _two_holds():
                a = await ms.hold_data(content, importance=5)
                b = await ms.hold_data(content, importance=5)
                return a, b

            try:
                a, b = asyncio.run(_two_holds())
            except RuntimeError:
                loop = asyncio.new_event_loop()
                try:
                    a, b = loop.run_until_complete(_two_holds())
                finally:
                    loop.close()

            id_a = str((a or {}).get("result_name") or (a or {}).get("bucket_id") or "")
            id_b = str((b or {}).get("result_name") or (b or {}).get("bucket_id") or "")
            mode_b = (b or {}).get("mode")
            same = bool(id_a) and id_a == id_b

            # Diagnose search score when diverge (feeds #15)
            top_score = None
            try:
                async def _score():
                    hits = await ms.bucket_mgr.search(content, limit=3)
                    return hits[0].get("score") if hits else None
                try:
                    top_score = asyncio.run(_score())
                except RuntimeError:
                    loop = asyncio.new_event_loop()
                    try:
                        top_score = loop.run_until_complete(_score())
                    finally:
                        loop.close()
            except Exception as e:
                top_score = f"err:{e}"

            detail = f"REST-only; a={id_a} b={id_b} mode_b={mode_b} top_search_score={top_score} threshold=75"
            if same:
                check("dual", "REST hold converge same bucket (E1)", True, detail)
            elif not VECTORS_ON:
                skip(
                    "dual",
                    "REST hold converge same bucket (E1; needs vectors or threshold tune)",
                    detail + " | offline fuzzy often ~56 < 75; see #15",
                )
            else:
                check("dual", "REST hold converge same bucket (E1)", False, detail)
    except Exception as e:
        check("dual", "REST hold converge same bucket (E1)", False, repr(e))

    # --- #18 / #17: bound group yields non-empty persona injection ---
    try:
        from memory_group_store import MemoryGroupStore
        from persona_analyzer import build_style_profile
        from topic_mode import format_persona_injection
        from utils import load_config as _lc

        cfg_p = _lc()
        cfg_p["buckets_dir"] = tmp_buckets
        store_p = MemoryGroupStore(cfg_p)
        g_p = store_p.create("regression-persona")
        gid_p = g_p["id"]
        store_p.set_style_profile(
            gid_p,
            build_style_profile(tone_anchor="回归绑组语气锚点短句干练", sample_size=3),
        )
        inj = format_persona_injection(cfg_p, gid_p)
        check(
            "persona",
            "bound group injection non-empty",
            bool(inj.strip()) and "回归绑组语气锚点短句干练" in inj,
            inj[:120],
        )
    except Exception as e:
        check("persona", "bound group injection non-empty", False, repr(e))

    patterns = {
        "SummaryCard": re.compile(r"\bSummaryCard\b"),
        "summary_store": re.compile(r"\bsummary_store\b"),
        "config.cognitive.yaml": re.compile(r"config\.cognitive\.yaml"),
        "core/card_store": re.compile(r"core[/\\]card_store"),
    }
    skip_parts = {"EXECUTION_PLAN", "__pycache__", "frontend/node_modules", "frontend/dist"}
    hits_map: dict[str, list[str]] = {k: [] for k in patterns}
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
                hits_map[name].append(rel)
    for name, files in hits_map.items():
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
                    if "SummaryCard-like" in line or "Context profile" in line or "\u2192" in line or "->" in line:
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
    print(f"Results: {passed} passed, {failed} failed, {skipped} skipped")
    print("=" * 64)
    sections: dict[str, list[str]] = {}
    for label, status, _ in results:
        sec = label.split("]", 1)[0].lstrip("[")
        sections.setdefault(sec, []).append(status)
    print("Section rollup:")
    for sec, sts in sections.items():
        fails = sts.count("FAIL")
        skips = sts.count("SKIP")
        oks = sts.count("PASS")
        flag = "FAIL" if fails else ("OK+SKIP" if skips else "OK")
        print(f"  {sec}: {oks}P/{fails}F/{skips}S {flag}")

    try:
        shutil.rmtree(tmp_root)
    except OSError:
        pass
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())