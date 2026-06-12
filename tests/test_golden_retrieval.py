# ============================================================
# Golden retrieval regression — query → expected memories in top-K
# 黄金检索回归：查询 → 期望记忆出现在 top-K 结果中
#
# Offline: no LLM or embedding API calls (synthetic corpus from golden_retrieval.json).
#
# Run:
#   python -m pytest tests/test_golden_retrieval.py -v --asyncio-mode=auto
# ============================================================

from __future__ import annotations

import json
from pathlib import Path

import pytest
import pytest_asyncio

GOLDEN_PATH = Path(__file__).resolve().parent / "golden_retrieval.json"


def _load_golden() -> dict:
    with open(GOLDEN_PATH, encoding="utf-8") as f:
        return json.load(f)


GOLDEN = _load_golden()
CASES = GOLDEN.get("cases") or []


@pytest_asyncio.fixture
async def golden_env(test_config, bucket_mgr, mock_embedding_engine):
    """
    Seed buckets + cards from golden_retrieval.json into isolated temp storage.
    Returns env dict with managers and key → entity id maps.
    """
    from card_store import CardStore
    from card_surfacing import CardSurfacing

    bucket_key_to_id: dict[str, str] = {}
    for item in GOLDEN.get("buckets") or []:
        key = item["key"]
        bid = await bucket_mgr.create(
            content=item["content"],
            tags=item.get("tags", []),
            importance=item.get("importance", 5),
            domain=item.get("domain", []),
            valence=item.get("valence", 0.5),
            arousal=item.get("arousal", 0.3),
            name=item.get("name"),
            bucket_type=item.get("type", "dynamic"),
        )
        bucket_key_to_id[key] = bid

    card_key_to_id: dict[str, str] = {}
    card_store = CardStore(test_config)
    for item in GOLDEN.get("cards") or []:
        key = item["key"]
        card_id = item.get("id") or f"gold{key}"
        card_store.save({
            "id": card_id,
            "chain_id": item.get("chain_id", "goldchain01"),
            "segment_group": item.get("segment_group", "gold:segment"),
            "segment_index": int(item.get("segment_index", 1)),
            "segment_total": int(item.get("segment_total", 1)),
            "node_start": int(item.get("node_start", 1)),
            "node_end": int(item.get("node_end", 1)),
            "node_order": item.get("node_order", [1]),
            "title": item.get("title", key),
            "summary": item.get("summary", ""),
            "excerpt": item.get("excerpt", ""),
            "category": item.get("category", "个人记忆"),
            "topic_labels": item.get("topic_labels", []),
            "timeline_order": int(item.get("timeline_order", 1)),
        })
        card_key_to_id[key] = card_id

    card_sf = CardSurfacing(test_config)

    return {
        "config": test_config,
        "bucket_mgr": bucket_mgr,
        "embedding": mock_embedding_engine,
        "card_sf": card_sf,
        "bucket_key_to_id": bucket_key_to_id,
        "card_key_to_id": card_key_to_id,
    }


def _bucket_ids_for_keys(env: dict, keys: list[str]) -> set[str]:
    mapping = env["bucket_key_to_id"]
    return {mapping[k] for k in keys if k in mapping}


def _card_ids_for_keys(env: dict, keys: list[str]) -> set[str]:
    mapping = env["card_key_to_id"]
    return {mapping[k] for k in keys if k in mapping}


async def _run_retrieval(env: dict, case: dict) -> list[str]:
    method = case.get("method", "bucket_search")
    query = case["query"]
    top_k = int(case.get("top_k", 5))

    if method == "bucket_search":
        results = await env["bucket_mgr"].search(query, limit=top_k)
        return [str(r.get("id", "")) for r in results]

    if method == "active_query":
        from memory_query import active_memory_query

        results = await active_memory_query(
            query,
            env["config"],
            env["bucket_mgr"],
            env["embedding"],
            limit=top_k,
        )
        return [str(r.get("id", "")) for r in results]

    if method == "card_match":
        scored = env["card_sf"].matching_cards(query, limit=top_k)
        return [str(card.get("id", "")) for _, card in scored]

    raise ValueError(f"Unknown retrieval method: {method}")


class TestGoldenCorpusIntegrity:
    """Sanity checks on the golden file itself."""

    def test_golden_file_loads(self):
        assert GOLDEN.get("version") == 1
        assert len(GOLDEN.get("buckets") or []) >= 5
        assert len(GOLDEN.get("cards") or []) >= 3
        assert len(CASES) >= 5

    def test_case_keys_reference_corpus(self):
        bucket_keys = {b["key"] for b in GOLDEN.get("buckets") or []}
        card_keys = {c["key"] for c in GOLDEN.get("cards") or []}
        for case in CASES:
            for key in case.get("expect_keys") or []:
                method = case.get("method", "bucket_search")
                if method == "card_match":
                    assert key in card_keys, f"{case['id']}: card key {key!r} missing"
                else:
                    assert key in bucket_keys, f"{case['id']}: bucket key {key!r} missing"


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
class TestGoldenRetrievalCases:
    """Each golden case: expected memory keys must appear in top-K retrieval results."""

    @pytest.mark.asyncio
    async def test_expected_in_top_k(self, golden_env, case):
        env = golden_env
        expect_keys = case.get("expect_keys") or []
        top_k = int(case.get("top_k", 5))
        method = case.get("method", "bucket_search")

        result_ids = await _run_retrieval(env, case)
        top_ids = set(result_ids[:top_k])

        if method == "card_match":
            expected_ids = _card_ids_for_keys(env, expect_keys)
        else:
            expected_ids = _bucket_ids_for_keys(env, expect_keys)

        missing = expected_ids - top_ids
        assert not missing, (
            f"case {case['id']}: query={case['query']!r} method={method} "
            f"expected keys {expect_keys} (ids {expected_ids}) not in top-{top_k} "
            f"got ids {result_ids[:top_k]}"
        )
