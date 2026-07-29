#!/usr/bin/env python3
"""
Persona / style profile tests.

Run:
  python -X utf8 tests/test_persona.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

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
print("PERSONA / STYLE PROFILE TESTS")
print("=" * 64)


# --- S1: sample + JSON parse ---
from persona_analyzer import (
    _parse_style_json,
    attach_style_profile_to_group,
    build_sample_from_rounds,
    build_style_profile,
    derive_from_import_enabled,
    analyze_conversation_style,
)
from topic_mode import get_persona_anchor, format_persona_injection
from memory_group_store import (
    DEFAULT_LIVE_GROUP_ID,
    MemoryGroupStore,
    ensure_default_live_group,
)

rounds = [
    {"user": "你好", "assistant": "嗨，说吧。"},
    {"user": "今天天气不错", "assistant": "是啊，挺舒服的。"},
    {"user": "写点代码", "assistant": "行，先从哪块开始？"},
    {"user": "测试模块", "assistant": "好，我帮你搭个骨架。"},
    {"user": "再加点注释", "assistant": "注释别太多，关键处写清就行。"},
    {"user": "收尾", "assistant": "搞定，还有别的吗？"},
    {"user": "没了", "assistant": "那先这样。"},
    {"user": "拜拜", "assistant": "回见。"},
    {"user": "等等", "assistant": "嗯？"},
    {"user": "谢谢", "assistant": "不客气。"},
]
sample, n = build_sample_from_rounds(rounds, max_tokens=500)
check("sample picks head/tail/middle", n >= 6 and "[用户]" in sample and "[助手]" in sample, f"n={n}")

raw_json = """```json
{
  "tone_anchor": "语气：短句、口语化，少废话。",
  "traits": {
    "tone": "随意",
    "common_words": ["行", "说吧"]
  }
}
```"""
parsed = _parse_style_json(raw_json)
check("parse style JSON", parsed is not None and "短句" in parsed["tone_anchor"])
check("parse bad JSON returns None", _parse_style_json("not json at all") is None)


async def test_analyze_silent_no_llm():
    cfg = {"persona": {"derive_from_import": True}, "dehydration": {}, "buckets_dir": "buckets"}
    out = await analyze_conversation_style(cfg, rounds=rounds[:2], dehydrator=MagicMock(api_available=False, client=None))
    return out is None


check("LLM unavailable returns None", asyncio.run(test_analyze_silent_no_llm()))


async def test_analyze_mock_llm():
    cfg = {"persona": {"derive_from_import": True}, "dehydration": {}, "buckets_dir": "buckets"}
    mock = MagicMock()
    mock.api_available = True
    mock.model = "test-model"
    mock.max_tokens = 512
    choice = MagicMock()
    choice.message.content = '{"tone_anchor":"测试语气锚点","traits":{"tone":"测试"}}'
    resp = MagicMock()
    resp.choices = [choice]
    mock.client = MagicMock()
    mock.client.chat.completions.create = AsyncMock(return_value=resp)
    out = await analyze_conversation_style(cfg, rounds=rounds[:3], dehydrator=mock)
    return out is not None and out.get("tone_anchor") == "测试语气锚点"


check("mock LLM produces profile", asyncio.run(test_analyze_mock_llm()))


check("derive_from_import default true", derive_from_import_enabled({"persona": {}}))
check("derive_from_import false", not derive_from_import_enabled({"persona": {"derive_from_import": False}}))


# --- S4: priority fallback ---
with tempfile.TemporaryDirectory() as tmp:
    os.environ["REVERIE_BUCKETS_DIR"] = tmp
    from utils import load_config

    cfg = load_config()
    cfg["buckets_dir"] = tmp
    cfg["persona"] = {"tone_anchor": "全局配置锚点"}

    store = MemoryGroupStore(cfg)
    g = store.create("测试组")
    gid = g["id"]

    check("no profile → config anchor", get_persona_anchor(cfg, gid) == "全局配置锚点")

    store.set_style_profile(gid, build_style_profile(tone_anchor="组级锚点", sample_size=3))
    check("group profile beats config", get_persona_anchor(cfg, gid) == "组级锚点")

    check("live group ignores profile", get_persona_anchor(cfg, DEFAULT_LIVE_GROUP_ID) == "全局配置锚点")

    cfg2 = {"persona": {}, "buckets_dir": tmp}
    anchor = get_persona_anchor(cfg2, None)
    check("hardcoded default fallback", "简洁" in anchor and "略犀利" in anchor)

    inj = format_persona_injection(cfg, gid)
    check("injection contains group anchor", "组级锚点" in inj)


# --- S3/S2: import attaches profile (mock LLM) ---
with tempfile.TemporaryDirectory() as tmp:
    os.environ["REVERIE_BUCKETS_DIR"] = tmp
    cfg = load_config()
    cfg["buckets_dir"] = tmp
    cfg["persona"] = {"derive_from_import": True}
    cfg["import"] = {"keep_recent_turns": 5, "slice_if_turns_gt": 99}

    text = """我：你好
DeepSeek：嗨，说吧。

---

我：写代码
DeepSeek：行，先从哪开始？"""

    async def run_import():
        from import_conversation import ImportConversationPipeline
        from persona_analyzer import analyze_conversation_style as real_analyze
        import persona_analyzer as pa

        mock = MagicMock()
        mock.api_available = True
        mock.model = "test"
        mock.max_tokens = 512
        choice = MagicMock()
        choice.message.content = '{"tone_anchor":"导入识别语气","traits":{"tone":"干练"}}'
        resp = MagicMock()
        resp.choices = [choice]
        mock.client = MagicMock()
        mock.client.chat.completions.create = AsyncMock(return_value=resp)

        original_attach = pa.attach_style_profile_to_group

        async def patched_attach(config, group_id, **kwargs):
            kwargs["dehydrator"] = mock
            return await original_attach(config, group_id, **kwargs)

        pa.attach_style_profile_to_group = patched_attach
        try:
            pipeline = ImportConversationPipeline(cfg)
            return await pipeline.import_text(text, title="测试导入", apply_slice=False)
        finally:
            pa.attach_style_profile_to_group = original_attach

    result = asyncio.run(run_import())
    gid = result.get("memory_group_id")
    store = MemoryGroupStore(cfg)
    saved = store.get(gid)
    sp = saved.get("style_profile") if saved else None
    check(
        "import writes style_profile to group json",
        isinstance(sp, dict) and sp.get("tone_anchor") == "导入识别语气",
        f"gid={gid}",
    )
    check("import API result includes style_profile", result.get("style_profile", {}).get("tone_anchor") == "导入识别语气")

    ensure_default_live_group(MemoryGroupStore(cfg))
    cfg["persona"]["derive_from_import"] = True

    async def live_skip():
        from persona_analyzer import attach_style_profile_to_group as attach
        mock = MagicMock(api_available=True, model="t", max_tokens=512, client=MagicMock())
        mock.client.chat.completions.create = AsyncMock()
        out = await attach(cfg, DEFAULT_LIVE_GROUP_ID, text="x", rounds=[{"user": "a", "assistant": "b"}], dehydrator=mock)
        return out is None and not mock.client.chat.completions.create.called

    check("live group skips analysis", asyncio.run(live_skip()))


print("=" * 64)
print(f"RESULTS: {passed} passed, {failed} failed")
print("=" * 64)
sys.exit(1 if failed else 0)
