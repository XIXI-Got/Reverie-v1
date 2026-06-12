"""Tests for T11 memory correction / feedback loop."""

import pytest

from utils import clamp_score


def test_clamp_score_saturates():
    assert clamp_score(-0.5) == 0.0
    assert clamp_score(1.5) == 1.0
    assert clamp_score(0.42) == 0.42
    assert clamp_score(2.0, 0.2, 1.0) == 1.0
    assert clamp_score("bad") == 0.0


def test_ensure_custom_scores_clamps_feedback_fields(bucket_mgr):
    cs = bucket_mgr._ensure_custom_scores_defaults(
        {"feedback_score": 1.8, "confidence": -0.3, "feedback_count": 3},
    )
    assert cs["feedback_score"] == 1.0
    assert cs["confidence"] == 0.0
    assert cs["feedback_count"] == 3


@pytest.mark.asyncio
async def test_helpful_increases_feedback_score(bucket_mgr):
    bid = await bucket_mgr.create(
        content="A test memory for helpful feedback.",
        name="FeedbackTest",
        custom_scores={"feedback_score": 0.5, "certainty": 0.5},
    )
    result = await bucket_mgr.apply_memory_feedback(bid, "helpful")
    assert "error" not in result
    assert result["feedback_score_after"] > result["feedback_score_before"]
    assert result["feedback_count"] == 1

    stored = await bucket_mgr.get(bid)
    cs = stored["metadata"]["custom_scores"]
    assert cs["feedback_score"] == pytest.approx(0.6, abs=0.01)
    assert 0.0 <= cs["feedback_score"] <= 1.0


@pytest.mark.asyncio
async def test_not_helpful_saturates_at_zero(bucket_mgr):
    bid = await bucket_mgr.create(
        content="Low confidence memory.",
        custom_scores={"feedback_score": 0.02, "certainty": 0.02},
    )
    for _ in range(5):
        result = await bucket_mgr.apply_memory_feedback(bid, "not_helpful")
        assert "error" not in result

    stored = await bucket_mgr.get(bid)
    cs = stored["metadata"]["custom_scores"]
    assert cs["feedback_score"] == 0.0
    assert cs["certainty"] == 0.0


@pytest.mark.asyncio
async def test_mark_wrong_sets_resolved_and_notes(bucket_mgr):
    bid = await bucket_mgr.create(content="Incorrect fact stored here.")
    result = await bucket_mgr.apply_memory_feedback(
        bid, "mark_wrong", notes="Date was wrong",
    )
    assert result["action"] == "mark_wrong"
    stored = await bucket_mgr.get(bid)
    assert stored["metadata"].get("resolved") is True
    assert "Date was wrong" in (stored["metadata"].get("correction_notes") or "")


@pytest.mark.asyncio
async def test_merge_combines_and_deletes_source(bucket_mgr):
    target = await bucket_mgr.create(content="Part A", name="Target")
    source = await bucket_mgr.create(content="Part B", name="Source")
    result = await bucket_mgr.apply_memory_feedback(
        source, "merge", target_id=target, notes="user merge",
    )
    assert result["target_id"] == target
    assert await bucket_mgr.get(source) is None

    merged = await bucket_mgr.get(target)
    assert "Part A" in merged["content"]
    assert "Part B" in merged["content"]
    assert "user merge" in (merged["metadata"].get("correction_notes") or "")


@pytest.mark.asyncio
async def test_split_extracts_new_bucket(bucket_mgr):
    body = "First segment.\n\nSecond segment to split."
    bid = await bucket_mgr.create(content=body, name="Splittable")
    result = await bucket_mgr.apply_memory_feedback(
        bid,
        "split",
        split_content="Second segment to split.",
        notes="split correction",
    )
    assert "error" not in result
    new_id = result["new_bucket_id"]
    child = await bucket_mgr.get(new_id)
    parent = await bucket_mgr.get(bid)
    assert child["content"].strip() == "Second segment to split."
    assert "Second segment to split." not in parent["content"]
    assert "split correction" in (parent["metadata"].get("correction_notes") or "")


@pytest.mark.asyncio
async def test_knowledge_type_rejected(bucket_mgr):
    kid = await bucket_mgr.create(
        content="Knowledge item",
        bucket_type="knowledge",
        domain=["tech"],
    )
    result = await bucket_mgr.apply_memory_feedback(kid, "helpful")
    assert "error" in result
