#!/usr/bin/env python3
"""
Thinking / reasoning_content stream resolution tests.

Run:
  python -X utf8 tests/test_thinking_stream.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for _p in (EMBER, EMBER / "core", EMBER / "stores", EMBER / "routers", EMBER / "wander"):
    sys.path.insert(0, str(_p))

from chat_engine import (
    _delta_reasoning_content,
    _parse_thinking,
    _resolve_thinking_and_content,
    _sse,
)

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
print("THINKING / REASONING STREAM TESTS")
print("=" * 64)

# --- tag fallback ---
tag_raw = "<thinking>先想一步</thinking>\n\n正式回复。"
tag_th, tag_vis = _parse_thinking(tag_raw)
check("parse thinking tags", tag_th == "先想一步" and "正式回复" in tag_vis)

# --- reasoning_content priority ---
th, saved = _resolve_thinking_and_content(
    "用户可见答案",
    "推理链内容",
    show_thinking=True,
)
check("reasoning_content beats tags path", th == "推理链内容" and saved == "用户可见答案")

th2, saved2 = _resolve_thinking_and_content(tag_raw, "", show_thinking=True)
check("tag fallback when no reasoning", th2 == "先想一步" and "正式回复" in saved2)

th3, saved3 = _resolve_thinking_and_content(tag_raw, "reasoner优先", show_thinking=True)
check("reasoning wins over inline tags", th3 == "reasoner优先")

th4, saved4 = _resolve_thinking_and_content(tag_raw, "", show_thinking=False)
check("show_thinking off stores no thinking", th4 == "" and saved4 == tag_raw)

# --- delta extraction ---
delta_obj = SimpleNamespace(reasoning_content="片段", content="答")
check("delta object reasoning", _delta_reasoning_content(delta_obj) == "片段")
check("delta dict reasoning", _delta_reasoning_content({"reasoning_content": "x"}) == "x")
check("delta empty", _delta_reasoning_content(SimpleNamespace(content="only")) is None)

# --- SSE event shapes ---
reasoning_evt = json.loads(_sse({"type": "reasoning", "content": "推"})[6:].strip())
check("reasoning SSE type", reasoning_evt.get("type") == "reasoning" and reasoning_evt.get("content") == "推")

done_evt = json.loads(_sse({
    "type": "done",
    "thinking": "完整思考",
    "content": "完整回复",
})[6:].strip())
check("done SSE thinking", done_evt.get("thinking") == "完整思考")

print("=" * 64)
print(f"RESULTS: {passed} passed, {failed} failed")
print("=" * 64)
sys.exit(1 if failed else 0)
