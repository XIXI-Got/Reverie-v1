# ============================================================
# Module: LLM Rerank (llm_rerank.py)
# Two rerankers live here:
#   - LLMReranker      (pointwise, legacy) — used by memory_service / emerge
#     to judge each candidate relevant/not with confidence, then re-sort.
#   - ListwiseReranker (listwise + soft RRF fusion) — used by card_surfacing
#     hybrid retrieval. Feeds title+excerpt, asks the LLM to order indices,
#     then soft-fuses LLM rank with the original rank (never full override).
# ============================================================

from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING

from openai import AsyncOpenAI

logger = logging.getLogger("ember.llm_rerank")

# ---------------------------------------------------------------------------
# Pointwise LLMReranker (legacy: memory_service / emerge)
# ---------------------------------------------------------------------------

RERANK_PROMPT = """你是一个记忆相关性判断助手。给定一个查询和若干候选记忆摘要，判断每条记忆是否与查询相关。

规则：
1. 对每条记忆，判断其与查询的相关性
2. relevant: true/false —— 是否与查询主题直接相关
3. confidence: 0.0~1.0 —— 判断置信度
4. reason: 简短说明（10字以内），为什么相关或不相关

输出格式（纯 JSON 数组，无其他内容）：
[
  {"id": "记忆ID", "relevant": true, "confidence": 0.85, "reason": "直接提到相关主题"},
  {"id": "记忆ID", "relevant": false, "confidence": 0.9, "reason": "主题无关"}
]"""


class LLMReranker:
    """Lightweight LLM-based relevance reranker for emerge results."""

    def __init__(self, config: dict):
        retrieval_cfg = config.get("retrieval", {}) or {}
        rr_cfg = retrieval_cfg.get("llm_rerank", {}) or {}
        self.enabled = bool(rr_cfg.get("enabled", False))
        self.min_confidence = float(rr_cfg.get("min_confidence", 0.6))
        self.max_items = int(rr_cfg.get("max_items", 15))

        if not self.enabled:
            self.client = None
            return

        dehy_cfg = config.get("dehydration", {}) or {}
        from env_config import resolve_api_key
        self.api_key = resolve_api_key(config)
        self.model = rr_cfg.get("model") or dehy_cfg.get("model", "deepseek-chat")
        self.base_url = rr_cfg.get("base_url") or dehy_cfg.get("base_url", "https://api.deepseek.com/v1")
        self.temperature = float(rr_cfg.get("temperature", 0.1))

        if self.api_key:
            self.client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=20.0,
            )
        else:
            self.client = None
            self.enabled = False

    async def rerank(
        self,
        query: str,
        candidates: list[dict],
    ) -> list[dict]:
        """Re-rank candidates by LLM relevance judgment (pointwise)."""
        if not self.enabled or not self.client:
            return candidates
        if not candidates:
            return []

        q = (query or "").strip()
        if len(q) < 2:
            return candidates

        items_for_llm = []
        for i, c in enumerate(candidates[:self.max_items]):
            sid = c.get("id", f"item_{i}")
            title = c.get("title", "")[:40]
            summary = c.get("summary", "")[:120]
            items_for_llm.append({
                "id": sid,
                "title": title,
                "summary": summary,
            })

        if not items_for_llm:
            return candidates

        user_msg = f"查询：{q}\n\n候选记忆：\n" + "\n".join(
            f"[{it['id']}] {it['title']}: {it['summary']}"
            for it in items_for_llm
        )

        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": RERANK_PROMPT},
                    {"role": "user", "content": user_msg[:3000]},
                ],
                max_tokens=600,
                temperature=self.temperature,
            )
            if not response.choices:
                return candidates
            raw = response.choices[0].message.content or ""
            judgments = self._parse(raw, items_for_llm)
        except Exception as e:
            logger.warning(f"LLM rerank failed: {e}")
            return candidates

        if not judgments:
            return candidates

        score_map: dict[str, float] = {}
        for j in judgments:
            jid = j.get("id", "")
            if j.get("relevant"):
                score_map[jid] = j.get("confidence", 0.5)
            else:
                score_map[jid] = j.get("confidence", 0.5) * 0.3

        for c in candidates:
            cid = c.get("id", "")
            if cid in score_map:
                c["rerank_score"] = round(score_map[cid], 4)
                c["reranked"] = True
            else:
                c["rerank_score"] = c.get("score", 0.0)
                c["reranked"] = False

        candidates.sort(
            key=lambda x: float(x.get("rerank_score", 0) or 0),
            reverse=True,
        )
        return candidates

    def _parse(self, raw: str, items: list[dict]) -> list[dict]:
        try:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0]
            data = json.loads(cleaned)
            if not isinstance(data, list):
                return []
            valid_ids = {it["id"] for it in items}
            out = []
            for d in data:
                if not isinstance(d, dict):
                    continue
                jid = str(d.get("id", ""))
                if jid not in valid_ids:
                    continue
                out.append({
                    "id": jid,
                    "relevant": bool(d.get("relevant", False)),
                    "confidence": max(0.0, min(1.0, float(d.get("confidence", 0.5)))),
                    "reason": str(d.get("reason", ""))[:20],
                })
            return out
        except Exception:
            return []


# ---------------------------------------------------------------------------
# ListwiseReranker (listwise + soft RRF fusion, for card_surfacing hybrid)
# ---------------------------------------------------------------------------

_SYS_LISTWISE = (
    "You are a memory relevance ranker. Given a query and a list of candidate "
    "memories (each with index, title, content), select the 20 most relevant "
    "memories and output their indices in DESCENDING order of relevance. "
    "Output JSON only: {\"ranking\": [i1, i2, ...]}. No explanation, no prose."
)

_JSON_STRIP_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class ListwiseReranker:
    """LLM-based listwise reranking (feed title + excerpt)."""

    def __init__(self, config: dict):
        retrieval_cfg = config.get("retrieval", {}) or {}
        rr_cfg = retrieval_cfg.get("llm_rerank", {}) or {}
        self.enabled = bool(rr_cfg.get("enabled", False))
        self.excerpt_chars = int(rr_cfg.get("excerpt_chars", 300))
        self.top_ask = int(rr_cfg.get("top_ask", 20))

        if not self.enabled:
            self.client = None
            return

        dehy_cfg = config.get("dehydration", {}) or {}
        providers = config.get("llm_providers", {}) or {}
        deepseek = providers.get("deepseek", {}) or {}
        from env_config import resolve_api_key

        self.api_key = resolve_api_key(config)
        self.model = rr_cfg.get("model") or deepseek.get("model") or dehy_cfg.get("model") or "deepseek-chat"
        self.base_url = (
            rr_cfg.get("base_url")
            or deepseek.get("base_url")
            or dehy_cfg.get("base_url")
            or "https://api.deepseek.com/v1"
        )
        self.temperature = float(rr_cfg.get("temperature", 0.0))

        if self.api_key:
            self.client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=60.0,
            )
        else:
            self.client = None
            self.enabled = False

    def _parse_ranking(self, raw: str, n: int) -> list[int]:
        t = _JSON_STRIP_RE.sub("", (raw or "").strip())
        try:
            data = json.loads(t)
        except Exception:
            return []
        ranking: list[int] = []
        if isinstance(data, dict) and isinstance(data.get("ranking"), list):
            for x in data["ranking"]:
                try:
                    idx = int(x)
                    if 0 <= idx < n and idx not in ranking:
                        ranking.append(idx)
                except (TypeError, ValueError):
                    continue
        return ranking

    async def rerank(self, query: str, candidates: list[dict]) -> list[int]:
        """Return candidate indices in descending relevance order (LLM view).

        ``candidates`` is a list of {id, title, excerpt}. Returns a list of
        indices into ``candidates`` (best first). Empty on failure/disabled.
        """
        if not self.enabled or not self.client or not candidates:
            return []
        q = (query or "").strip()
        if not q:
            return []
        lines = []
        for i, c in enumerate(candidates):
            t = (c.get("title") or "")[:40]
            s = (c.get("excerpt") or c.get("summary") or "")[: self.excerpt_chars]
            lines.append(f"[{i}] {t} | {s}")
        user = f"QUERY: {q}\n\n" + "\n".join(lines)
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": _SYS_LISTWISE},
                    {"role": "user", "content": user},
                ],
                max_tokens=800,
                temperature=self.temperature,
            )
            if not response.choices:
                return []
            raw = (response.choices[0].message.content or "").strip()
            return self._parse_ranking(raw, len(candidates))
        except Exception as e:
            logger.warning(f"LLM listwise rerank failed: {e}")
            return []
