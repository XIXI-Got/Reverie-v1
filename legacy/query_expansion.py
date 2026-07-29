# ============================================================
# Module: Query Expansion (query_expansion.py)
# LLM-powered synonym query expansion for retrieval recall.
# 查询同义扩展：LLM 生成同义/近似查询，不推断答案。
#
# Design:
#   - Takes a user query and asks LLM to produce 2-4 synonymous
#     rephrasings that preserve the core intent.
#   - Never infers answers — only alternative search queries.
#   - Uses the same API client pattern as Dehydrator.
#   - Optional: disabled by config (retrieval.query_expansion.enabled).
# ============================================================

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from openai import AsyncOpenAI

logger = logging.getLogger("reverie.query_expansion")

QUERY_EXPANSION_PROMPT = """你是一个查询扩展助手。请将用户的搜索查询改写为 2-4 个同义/近似表达。

规则：
1. 保持原查询的核心意图和主题不变
2. 不要推断答案——只改写查询措辞
3. 可以替换近义词、调整语序、补充常见别称
4. 如果查询本身已经很精炼，至少输出 2 个变体
5. 中文查询返回中文，英文查询返回英文

输出格式（纯 JSON，无其他内容）：
{
  "expansions": ["改写1", "改写2", "改写3"]
}"""


class QueryExpander:
    """LLM-based query synonym expansion."""

    def __init__(self, config: dict):
        retrieval_cfg = config.get("retrieval", {}) or {}
        qe_cfg = retrieval_cfg.get("query_expansion", {}) or {}
        self.enabled = bool(qe_cfg.get("enabled", False))
        self.max_expansions = int(qe_cfg.get("max_expansions", 3))

        if not self.enabled:
            self.client = None
            return

        dehy_cfg = config.get("dehydration", {})
        from env_config import resolve_api_key
        self.api_key = resolve_api_key(config)
        self.model = qe_cfg.get("model") or dehy_cfg.get("model", "deepseek-chat")
        self.base_url = qe_cfg.get("base_url") or dehy_cfg.get("base_url", "https://api.deepseek.com/v1")
        self.temperature = float(qe_cfg.get("temperature", 0.0))

        if self.api_key:
            self.client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=15.0,
            )
        else:
            self.client = None
            self.enabled = False

    async def expand(self, query: str) -> list[str]:
        """Generate synonym query expansions. Returns empty list if disabled or failed."""
        if not self.enabled or not self.client:
            return []
        q = (query or "").strip()
        if len(q) < 3:
            return []

        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": QUERY_EXPANSION_PROMPT},
                    {"role": "user", "content": q},
                ],
                max_tokens=200,
                temperature=self.temperature,
            )
            if not response.choices:
                return []
            raw = response.choices[0].message.content or ""
            return self._parse(raw, q)
        except Exception as e:
            logger.warning(f"Query expansion failed: {e}")
            return []

    def _parse(self, raw: str, original: str) -> list[str]:
        try:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0]
            data = json.loads(cleaned)
            exps = data.get("expansions", [])
            if not isinstance(exps, list):
                return []
            out: list[str] = []
            seen = {original}
            for e in exps:
                e = str(e).strip()
                if e and e != original and e not in seen:
                    seen.add(e)
                    out.append(e)
            return out[:self.max_expansions]
        except (json.JSONDecodeError, Exception):
            return []