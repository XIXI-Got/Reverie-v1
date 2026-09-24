#!/usr/bin/env python3
"""run_experiment writes plan/results/summary and executes parsed tool steps."""
import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for p in (EMBER, EMBER / "core", EMBER / "stores"):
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


async def run(tmp):
    from project_store import ProjectStore
    from file_workspace import FileWorkspace
    from agent_experiment import parse_step, run_experiment, sanitize_experiment_name

    parsed = parse_step('reindex_card(card_id=card_abc)')
    check("parse call form", parsed == {"tool": "reindex_card", "arguments": {"card_id": "card_abc"}}, str(parsed))
    parsed_j = parse_step('{"tool":"breath","arguments":{"query":"hello"}}')
    check("parse json form", parsed_j["tool"] == "breath" and parsed_j["arguments"]["query"] == "hello", str(parsed_j))
    check("parse narrative is none", parse_step("先改卡片正文再检索") is None)

    cfg = {"buckets_dir": os.path.join(tmp, "buckets")}
    store = ProjectStore(cfg)
    proj = store.create("Exp", path=os.path.join(tmp, "proj"))
    ws = FileWorkspace(proj["id"], cfg)
    calls = []

    async def execute_tool(name, args):
        calls.append((name, dict(args)))
        if name == "file_write":
            return ws.execute(name, args)
        if name == "file_read":
            return ws.execute(name, args)
        return f"ok:{name}"

    summary = await run_experiment(
        experiment_name="reindex-loop",
        description="改卡片后重算再检索",
        steps=[
            '{"tool":"file_write","arguments":{"path":"notes.md","content":"alpha-token"}}',
            "file_read(path=notes.md)",
            "用自然语言描述的步骤",
            "reindex_card(card_id=card_x)",
        ],
        expected_outcome="命中新正文",
        workspace=ws,
        execute_tool=execute_tool,
    )
    root = Path(proj["root"]) / "experiments" / "reindex-loop"
    check("plan exists", (root / "plan.md").is_file())
    check("results exists", (root / "results.md").is_file())
    check("summary exists", (root / "summary.md").is_file())
    check("template exists", (Path(proj["root"]) / "experiments" / "_template.md").is_file())
    plan = (root / "plan.md").read_text(encoding="utf-8")
    check("plan has description", "改卡片后重算再检索" in plan)
    results = (root / "results.md").read_text(encoding="utf-8")
    check("results recorded file_write", "file_write" in results)
    check("narrative skipped", "未解析为工具调用" in results)
    check("summary returned", "reindex-loop" in summary)
    check("file_write executed", any(c[0] == "file_write" for c in calls), str(calls))
    check("reindex step executed", any(c[0] == "reindex_card" for c in calls), str(calls))
    check("notes persisted", "alpha-token" in ws.read("notes.md"))
    hist = ws.read("experiments/reindex-loop/summary.md")
    check("history readable via file_read path", "成功:" in hist or "成功:" in summary)

    bad = False
    try:
        sanitize_experiment_name("../escape")
    except Exception:
        bad = True
    check("reject path-like experiment name", bad)


def main():
    tmp = tempfile.mkdtemp(prefix="ember_agent_exp_")
    try:
        asyncio.run(run(tmp))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("=" * 64)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 64)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
