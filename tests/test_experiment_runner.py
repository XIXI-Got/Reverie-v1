#!/usr/bin/env python3
"""Minimal ExperimentRunner: definition parse + fake multi-turn run."""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for p in (EMBER, EMBER / "core", EMBER / "stores", EMBER / "routers"):
    sys.path.insert(0, str(p))

passed = failed = 0


def check(name, cond, details=""):
    global passed, failed
    if cond:
        print(f"[PASS] {name}")
        passed += 1
    else:
        print(f"[FAIL] {name}")
        if details:
            print(f"       {details}")
        failed += 1


class FakeStore:
    async def create(self, **kwargs):
        self.kwargs = kwargs
        return {"id": "conv_exp"}


class FakeEngine:
    def __init__(self):
        self.prompts = []

    async def stream_reply(self, conv_id, user_text, **_):
        self.prompts.append((conv_id, user_text))
        yield 'data: {"type":"memory","items":[{"id":"c1"}]}\n\n'
        yield 'data: {"type":"token","content":"ok:"}\n\n'
        yield f'data: {json.dumps({"type":"done","content":"ok:"+user_text,"timing":{"total_ms":9}}, ensure_ascii=False)}\n\n'


async def run_case(tmp):
    from experiment_runner import normalize_definition, start_run, get_run

    defn = normalize_definition({
        "name": "iso",
        "mode": "project",
        "project_id": "alpha",
        "pause_each_turn": False,
        "turns": ["hello", {"user": "second"}],
        "junk": 1,
    })
    check("normalize turns", len(defn["turns"]) == 2, str(defn["turns"]))
    check("normalize mode", defn["mode"] == "project")
    check("drop junk key", "junk" not in defn)

    cfg = {"buckets_dir": os.path.join(tmp, "buckets")}
    store = FakeStore()
    engine = FakeEngine()
    run = await start_run(defn, store, engine, cfg)
    if run._task:
        await run._task
    check("run done", run.status == "done", run.status)
    check("two prompts", len(engine.prompts) == 2, str(engine.prompts))
    check("bound project on conv", store.kwargs.get("project_id") == "alpha", str(store.kwargs))
    summary_path = os.path.join(run.dir, "summary.json")
    trans_path = os.path.join(run.dir, "transcript.jsonl")
    check("summary exists", os.path.isfile(summary_path))
    lines = Path(trans_path).read_text(encoding="utf-8").strip().splitlines()
    check("transcript two turns", len(lines) == 2, str(len(lines)))
    rec0 = json.loads(lines[0])
    check("memory hits recorded", rec0.get("memory_hits") == 1, str(rec0))
    check("assistant captured", rec0.get("assistant") == "ok:hello", str(rec0.get("assistant")))
    live = get_run(run.id)
    check("active registry", live is run)


def main():
    tmp = tempfile.mkdtemp(prefix="ember_exp_")
    try:
        asyncio.run(run_case(tmp))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("=" * 64)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 64)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
