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

    text = """[我] 你好
[助手] 嗨，说吧。

---

[我] 写代码
[助手] 行，先从哪开始？"""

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



# --- #18 calibration: objective metrics + mock loop ---
print("-" * 64)
print("PERSONA CALIBRATION (#18)")
print("-" * 64)

from persona_calibration import (
    apply_pending_calibration,
    compute_text_metrics,
    run_calibration,
    score_objective,
    split_train_holdout,
    derive_constraints_from_texts,
)

t1 = "行，先说重点。别绕。"
t2 = "行，先说重点。别绕。"
m1 = compute_text_metrics(t1)
m2 = compute_text_metrics(t2)
check("metrics identical texts equal mean_len", abs(m1["mean_sentence_length"] - m2["mean_sentence_length"]) < 1e-9)
score_same, dims_same = score_objective(t1, t2, {"common_words": ["行", "先说"]})
check("objective identical ~100", score_same >= 95, f"score={score_same} dims={dims_same}")
score_diff, _ = score_objective(
    "嗯……这个嘛，或许我们可以慢慢探讨一下可能性？！",
    "行。先说。",
    {"common_words": ["行"]},
)
check("objective divergent lower", score_diff < score_same, f"diff={score_diff} same={score_same}")

short_rounds = [{"user": "a", "assistant": "b"} for _ in range(3)]
_, _, skip = split_train_holdout(short_rounds, holdout_n=3)
check("skip when <5 rounds", skip is not None and "不足" in skip, skip or "")

train, holdout, skip2 = split_train_holdout(rounds, holdout_n=3)
check("split ok", skip2 is None and len(holdout) == 3 and len(train) >= 2, f"train={len(train)} hold={len(holdout)}")
train_assistants = {r["assistant"] for r in train}
hold_assistants = {h["assistant"] for h in holdout}
check(
    "holdout content disjoint from train",
    hold_assistants.isdisjoint(train_assistants),
    f"overlap={hold_assistants & train_assistants}",
)
check(
    "holdout isolated from train list",
    all(h not in train for h in holdout),
)

cons = derive_constraints_from_texts([r["assistant"] for r in train])
check("heuristic constraints has sentence_length", isinstance(cons.get("sentence_length"), dict))

# history profile without constraints: injection must not crash
with tempfile.TemporaryDirectory() as tmp:
    os.environ["REVERIE_BUCKETS_DIR"] = tmp
    cfg = load_config()
    cfg["buckets_dir"] = tmp
    cfg["persona"] = {
        "tone_anchor": "全局",
        "calibration": {"enabled": True, "max_rounds": 2, "holdout_rounds": 3, "weights": {"sentence_length": 1, "punctuation": 1, "tone": 1.5}},
    }
    store = MemoryGroupStore(cfg)
    g = store.create("校准组")
    gid = g["id"]
    store.set_style_profile(gid, build_style_profile(tone_anchor="旧锚点无约束", sample_size=2))
    inj = format_persona_injection(cfg, gid)
    check("legacy profile injection ok", "旧锚点无约束" in inj)

    # pending_confirm must not overwrite effective anchor
    async def mock_calib():
        call_n = {"n": 0}
        mock = MagicMock()
        mock.api_available = True
        mock.model = "test"
        mock.max_tokens = 512

        async def fake_create(**kwargs):
            call_n["n"] += 1
            sys_msg = ""
            for m in kwargs.get("messages") or []:
                if m.get("role") == "system":
                    sys_msg = m.get("content") or ""
            choice = MagicMock()
            # First calls: analysis / trial / judge / revise — control scores via judge JSON
            if "风格评审" in sys_msg or "风格评审员" in sys_msg:
                # Round1 high, Round2 low -> best should be round1
                if call_n["n"] < 20:
                    # early judges high
                    if call_n["n"] <= 12:
                        choice.message.content = '{"tone":90,"persona":88,"meme":85,"suggestion":"保持短句"}'
                    else:
                        choice.message.content = '{"tone":40,"persona":35,"meme":30,"suggestion":"变差了"}'
                else:
                    choice.message.content = '{"tone":40,"persona":35,"meme":30,"suggestion":"变差了"}'
            elif "修订" in sys_msg:
                choice.message.content = '{"tone_anchor":"修订后较差锚点请勿选中","traits":{"tone":"差"},"constraints":{"sentence_length":{"target":40,"range":[20,80]},"common_words":[]}}'
            elif "语气锚点" in sys_msg and "严格按" in sys_msg:
                choice.message.content = "行，先说。"
            else:
                # analysis
                choice.message.content = '{"tone_anchor":"校准草稿短句锚点","traits":{"tone":"干练","common_words":["行","先说"]},"constraints":{"sentence_length":{"target":10,"range":[4,20]},"common_words":["行","先说"],"punctuation":{"question":0.05,"exclamation":0.01,"ellipsis":0.02},"emoji_rate":0.0,"addressing":"不称呼","paragraph_style":"短段"}}'
            resp = MagicMock()
            resp.choices = [choice]
            return resp

        mock.client = MagicMock()
        mock.client.chat.completions.create = AsyncMock(side_effect=fake_create)

        # seed effective anchor
        store.set_style_profile(gid, build_style_profile(tone_anchor="生效中旧锚点", sample_size=6))
        before = store.get(gid)["style_profile"]["tone_anchor"]

        sample_rounds = [
            {"user": f"u{i}", "assistant": f"行，先说重点{i}。"} for i in range(6)
        ]
        out = await run_calibration(
            cfg, gid, rounds=sample_rounds, dehydrator=mock, group_store=store
        )
        after = store.get(gid)["style_profile"]
        return out, before, after

    out, before, after = asyncio.run(mock_calib())
    check("calibration ok", out.get("ok") is True, str(out.get("skip_reason")))
    check(
        "pending does not overwrite effective anchor",
        after.get("tone_anchor") == "生效中旧锚点" == before,
        f"before={before} after={after.get('tone_anchor')}",
    )
    cal = after.get("calibration") or {}
    check("status pending_confirm", cal.get("status") == "pending_confirm", str(cal.get("status")))
    check("pending_tone_anchor present", bool(cal.get("pending_tone_anchor")), str(cal.get("pending_tone_anchor")))
    # best-of: pending should be the high-scoring draft, not the revised-worse one when possible
    pending = str(cal.get("pending_tone_anchor") or "")
    check(
        "best score not necessarily last revise",
        "较差" not in pending or cal.get("score", 0) < 50,
        f"pending={pending} score={cal.get('score')}",
    )

    applied = apply_pending_calibration(cfg, gid, action="apply", group_store=store)
    check("apply ok", applied.get("ok") is True, str(applied.get("skip_reason")))
    final = store.get(gid)["style_profile"]
    check(
        "apply updates effective anchor",
        final.get("tone_anchor") == cal.get("pending_tone_anchor"),
        final.get("tone_anchor"),
    )
    check("status applied", (final.get("calibration") or {}).get("status") == "applied")

    # skip path
    skip_out = asyncio.run(run_calibration(cfg, gid, rounds=short_rounds, dehydrator=MagicMock(api_available=True, client=MagicMock()), group_store=store))
    check("skip insufficient rounds", skip_out.get("ok") is False and "不足" in str(skip_out.get("skip_reason")), str(skip_out))

    # A group with no prior profile must not adopt the draft before confirmation.
    fresh_rounds = [{"user": f"q{i}", "assistant": f"行，先说重点{i}。"} for i in range(6)]

    async def calibrate_with_mock(target_gid):
        mock = MagicMock(api_available=True, model="test", max_tokens=512)

        async def fake_create(**kwargs):
            sys_msg = ""
            for m in kwargs.get("messages") or []:
                if m.get("role") == "system":
                    sys_msg = m.get("content") or ""
            choice = MagicMock()
            if "风格评审" in sys_msg:
                choice.message.content = '{"tone":90,"persona":88,"meme":85,"suggestion":"保持短句"}'
            elif "修订" in sys_msg:
                choice.message.content = '{"tone_anchor":"修订版锚点","traits":{},"constraints":{}}'
            elif "严格按" in sys_msg:
                choice.message.content = "行，先说。"
            else:
                choice.message.content = '{"tone_anchor":"新组校准锚点","traits":{"tone":"干练"},"constraints":{"sentence_length":{"target":10,"range":[4,20]}}}'
            resp = MagicMock()
            resp.choices = [choice]
            return resp

        mock.client = MagicMock()
        mock.client.chat.completions.create = AsyncMock(side_effect=fake_create)
        return await run_calibration(
            cfg, target_gid, rounds=fresh_rounds, dehydrator=mock, group_store=store
        )

    fresh_gid = store.create("未校准新组")["id"]
    fresh_default = get_persona_anchor(cfg, fresh_gid)
    fresh_out = asyncio.run(calibrate_with_mock(fresh_gid))
    check("fresh group calibration ok", fresh_out.get("ok") is True, str(fresh_out.get("skip_reason")))
    fresh_sp = store.get(fresh_gid)["style_profile"]
    fresh_cal = fresh_sp.get("calibration") or {}
    check(
        "fresh group keeps effective anchor empty while pending",
        not str(fresh_sp.get("tone_anchor") or "").strip()
        and fresh_cal.get("status") == "pending_confirm"
        and bool(fresh_cal.get("pending_tone_anchor")),
        f"anchor={fresh_sp.get('tone_anchor')!r} status={fresh_cal.get('status')}",
    )
    check(
        "fresh group injection falls back to default anchor",
        get_persona_anchor(cfg, fresh_gid) == fresh_default
        and bool(format_persona_injection(cfg, fresh_gid).strip()),
    )
    apply_pending_calibration(cfg, fresh_gid, action="apply", group_store=store)
    check(
        "fresh group anchor takes effect only after apply",
        get_persona_anchor(cfg, fresh_gid) == fresh_cal.get("pending_tone_anchor"),
        get_persona_anchor(cfg, fresh_gid),
    )

    reject_gid = store.create("放弃校准组")["id"]
    asyncio.run(calibrate_with_mock(reject_gid))
    rejected = apply_pending_calibration(cfg, reject_gid, action="reject", group_store=store)
    reject_sp = store.get(reject_gid)["style_profile"]
    check(
        "reject leaves effective anchor empty",
        rejected.get("ok") is True
        and (reject_sp.get("calibration") or {}).get("status") == "rejected"
        and not str(reject_sp.get("tone_anchor") or "").strip(),
        str(reject_sp.get("tone_anchor")),
    )


print("=" * 64)
print(f"RESULTS: {passed} passed, {failed} failed")
print("=" * 64)
sys.exit(1 if failed else 0)
