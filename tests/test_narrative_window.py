# ============================================================
# T8: Heuristic-first narrative window selection
# ============================================================

import pytest

from narrative_window import (
    is_followup_query,
    try_heuristic_window,
    select_narrative_window,
    heuristic_window,
)
from utils import load_config


@pytest.fixture
def config():
    return load_config()


class TestFollowupQuery:
    def test_chinese_deictic(self):
        assert is_followup_query("刚才那个是什么意思")
        assert is_followup_query("你刚才说的")

    def test_english_deictic(self):
        assert is_followup_query("What did you mean by that")
        assert is_followup_query("Can you explain this earlier point")

    def test_unrelated_not_followup(self):
        assert not is_followup_query("今天天气不错")


class TestTryHeuristicWindow:
    def test_greeting_narrow(self, config):
        win, reason = try_heuristic_window("你好", None, config)
        assert win == {"before": 0, "after": 1}
        assert reason == "greeting"

    def test_continuation_expands_after(self, config):
        win, reason = try_heuristic_window("继续", None, config)
        assert win == {"before": 1, "after": 2}
        assert reason == "continuation"

    def test_followup_expands_before(self, config):
        win, reason = try_heuristic_window("刚才那个呢", None, config)
        assert win == {"before": 2, "after": 1}
        assert reason == "followup"

    def test_detail_with_followup_prefers_wide(self, config):
        win, reason = try_heuristic_window("刚才那个是什么意思", None, config)
        assert win == {"before": 2, "after": 2}
        assert reason == "detail"

    def test_fresh_topic_no_backward(self, config):
        win, reason = try_heuristic_window("换个话题聊吧", None, config)
        assert win == {"before": 0, "after": 1}
        assert reason == "fresh_topic"

    def test_detail_wide(self, config):
        win, reason = try_heuristic_window("具体是什么意思", None, config)
        assert win == {"before": 2, "after": 2}
        assert reason == "detail"

    def test_medium_neutral_ambiguous(self, config):
        win, reason = try_heuristic_window("今天小猫在喝茶", None, config)
        assert win is None
        assert reason == "ambiguous"

    def test_heuristic_fallback_uses_default(self, config):
        win = heuristic_window("今天小猫在喝茶", None, config)
        assert win["before"] >= 0
        assert win["after"] >= 0


@pytest.mark.asyncio
async def test_select_skips_llm_for_greeting(config):
    called = False

    class FakeClient:
        class chat:
            class completions:
                @staticmethod
                async def create(**kwargs):
                    nonlocal called
                    called = True
                    raise AssertionError("LLM should not be called")

    result = await select_narrative_window(
        "你好",
        None,
        config,
        client=FakeClient(),
    )
    assert result["source"] == "heuristic"
    assert result["reason"] == "greeting"
    assert result["before"] == 0
    assert not called


@pytest.mark.asyncio
async def test_select_calls_llm_when_ambiguous(config):
    called = False

    class FakeChoice:
        message = type("M", (), {"content": "1,1"})()

    class FakeClient:
        class chat:
            class completions:
                @staticmethod
                async def create(**kwargs):
                    nonlocal called
                    called = True

                    class Resp:
                        choices = [FakeChoice()]

                    return Resp()

    result = await select_narrative_window(
        "今天小猫在喝茶",
        None,
        config,
        client=FakeClient(),
    )
    assert called
    assert result["source"] == "ai"
    assert result["before"] == 1
    assert result["after"] == 1
