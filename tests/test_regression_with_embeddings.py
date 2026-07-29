#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#15 Vector-on regression + merge_at_write diagnosis.

Requires REVERIE_EMBEDDING_API_KEY (Bailian / DashScope). Incurs API cost.

Offline note from #10/#14 (vectors OFF):
  identical-content bucket_mgr.search score ~56.11 < merge_threshold 75
  → two holds do not merge. #15 confirms whether vectors lift the score
  above threshold (env difference) or merge still fails (E1 regression).

Run:
  set REVERIE_EMBEDDING_API_KEY=sk-...
  python -X utf8 tests/test_regression_with_embeddings.py

Without a key: exits 0 after SKIP (CI-safe).
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
CHECKLIST = ROOT / "tests" / "test_regression_checklist.py"
REPORT_OUT = ROOT / "tests" / "merge_diagnosis_last.json"

KEY = (
    os.environ.get("REVERIE_EMBEDDING_API_KEY", "").strip()
    or os.environ.get("REVERIE_API_KEY", "").strip()
)


def _run_checklist() -> int:
    env = os.environ.copy()
    env["REVERIE_REGRESSION_WITH_EMBEDDINGS"] = "1"
    env["REVERIE_EMBEDDING_API_KEY"] = KEY
    print("-" * 64)
    print("Running reinforced checklist with embeddings ON")
    print("-" * 64)
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(CHECKLIST)],
        cwd=str(ROOT),
        env=env,
    )
    return proc.returncode


def _run_merge_diagnosis() -> int:
    """Isolated subprocess: WAL check + two identical holds + search score."""
    tmp = tempfile.mkdtemp(prefix="reverie_merge_diag_")
    buckets = os.path.join(tmp, "buckets")
    cfg_path = os.path.join(tmp, "config.ember.yaml")
    os.makedirs(buckets, exist_ok=True)
    Path(cfg_path).write_text(
        "buckets_dir: buckets\n"
        "merge_threshold: 75\n"
        "memory:\n  merge_at_write: true\n"
        "dehydration:\n  model: test-model\n  base_url: http://localhost\n"
        "embedding:\n  enabled: true\n  model: text-embedding-v4\n"
        "  base_url: https://dashscope.aliyuncs.com/compatible-mode/v1\n",
        encoding="utf-8",
    )

    diag = Path(tmp) / "_merge_diag.py"
    diag.write_text(
        f'''# -*- coding: utf-8 -*-
import asyncio, json, os, sqlite3, sys
from pathlib import Path
ROOT = Path(r"{str(ROOT)}")
EMBER = ROOT / "Ember"
for p in (EMBER, EMBER/"core", EMBER/"stores", EMBER/"routers", EMBER/"wander"):
    sys.path.insert(0, str(p))
import api

content = "merge-diag identical content for E1 probe 7f3a9c"
ms = api.memory_service
report = {{"merge_threshold": 75, "offline_note_score_was": 56.11}}

async def run():
    ee = api.embedding_engine
    report["embedding_enabled"] = bool(getattr(ee, "enabled", False))
    report["db_path"] = getattr(ee, "db_path", None)
    db = report["db_path"]
    if db and Path(db).is_file():
        conn = sqlite3.connect(db)
        report["journal_mode"] = conn.execute("PRAGMA journal_mode").fetchone()[0]
        conn.close()
    elif db:
        # force open via engine path if file created on first write
        report["journal_mode"] = None
    a = await ms.hold_data(content, importance=5)
    hits = await ms.bucket_mgr.search(content, limit=3)
    top = hits[0] if hits else {{}}
    report["top_search_score_after_first"] = top.get("score")
    report["top_id"] = top.get("id") or (top.get("metadata") or {{}}).get("name")
    b = await ms.hold_data(content, importance=5)
    report["first"] = {{"mode": a.get("mode"), "id": a.get("result_name")}}
    report["second"] = {{"mode": b.get("mode"), "id": b.get("result_name")}}
    report["converged"] = a.get("result_name") == b.get("result_name")
    # WAL after writes
    db = getattr(api.embedding_engine, "db_path", None)
    if db and Path(db).is_file():
        conn = sqlite3.connect(db)
        report["journal_mode"] = conn.execute("PRAGMA journal_mode").fetchone()[0]
        conn.close()
    score = report.get("top_search_score_after_first")
    if report["converged"]:
        report["verdict"] = "PASS_merge_with_vectors"
    elif score is not None and float(score) < 75:
        report["verdict"] = "SCORE_STILL_BELOW_THRESHOLD_possible_E1_regression"
    else:
        report["verdict"] = "DIVERGED_despite_high_score_investigate"

asyncio.run(run())
out = Path(r"{str(Path(tmp) / 'merge_diagnosis.json')}")
out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
print("VERDICT", report.get("verdict"), "score", report.get("top_search_score_after_first"),
      "journal", report.get("journal_mode"))
''',
        encoding="utf-8",
    )

    env = os.environ.copy()
    env.update({
        "REVERIE_BUCKETS_DIR": buckets,
        "EMBER_CONFIG": cfg_path,
        "REVERIE_CONFIG": cfg_path,
        "REVERIE_EMBEDDING_API_KEY": KEY,
    })
    print("-" * 64)
    print("MERGE DIAGNOSIS (merge_at_write / threshold 75)")
    print("-" * 64)
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(diag)],
        cwd=str(ROOT),
        env=env,
    )
    report_path = Path(tmp) / "merge_diagnosis.json"
    if report_path.is_file():
        text = report_path.read_text(encoding="utf-8")
        REPORT_OUT.write_text(text, encoding="utf-8")
        print("wrote", REPORT_OUT)
    return proc.returncode


def main() -> int:
    print("=" * 64)
    print("REGRESSION WITH EMBEDDINGS (#15)")
    print("=" * 64)
    if not KEY:
        print("[SKIP] suite: set REVERIE_EMBEDDING_API_KEY to run (costs money)")
        print("       Offline merge note: identical search score ~56.11 < threshold 75")
        print("       See Ember/EXECUTION_PLAN_BACKEND_HARDENING.md #15")
        return 0

    rc1 = _run_checklist()
    rc2 = _run_merge_diagnosis()
    if rc1 or rc2:
        print(f"[FAIL] checklist_rc={rc1} merge_diag_rc={rc2}")
        return 1
    print("[PASS] #15 checklist + merge diagnosis finished")
    return 0


if __name__ == "__main__":
    sys.exit(main())