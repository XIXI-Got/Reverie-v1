# ============================================================
# Module: Concept Expand (concept_expand.py)
# LLM-powered "concept" query rewriting for retrieval recall.
# 概念化查询扩展：把具体专有名词替换为「类别词」，保留语义类别、
# 只去掉具体名字。避免 LLM 直接猜答案（答案泄露），同时扩大检索面。
#
# Design (v2 - category extraction):
#   - v1 rewrote the whole query into a sentence, which dragged in
#     high-frequency noise words (person names, verbs, question words)
#     and drowned the target card. v2 asks the LLM to output ONLY the
#     category words (顿号-separated), so the retrieval query stays clean.
#   - Never outputs concrete names -> no answer leakage.
#   - Uses the same API client pattern as QueryExpander / LLMReranker.
#   - Optional: disabled by config (retrieval.concept_expand.enabled).
# ============================================================

from __future__ import annotations

import logging
import re

from openai import AsyncOpenAI

logger = logging.getLogger("ember.concept_expand")

# 只输出「类别词」：把具体名称（电影名/书名/品牌/地名/数字）换成类别词，
# 严禁输出人名/称谓/动词/疑问词（这些是噪声，会把目标卡淹没）。
CONCEPT_PROMPT = (
    "你是一个检索关键词提取助手。给定一个用户问题，提取问题主题对应的「类别词」，用于检索记忆。"
    "要求："
    "1. 只输出类别词，用顿号「、」分隔，例如「科幻电影」「宠物狗」「技术领域」「一座城市」。"
    "2. 严禁输出人名、称谓（沈砚、陆衍、妈妈、朋友等）、动词（看过、学习、担心等）、疑问词（什么、哪些、怎么等）。"
    "3. 把具体名称（电影名、书名、品牌、地名、数字）替换成它的类别词，例如《降临》→科幻电影。"
    "4. 输出 1-3 个最相关的类别词即可。"
    "5. 只输出纯文本，不要 JSON、不要解释、不要 markdown。"
)

# 噪声过滤：类别词里不应出现的动词/疑问词/高频人物，出现则丢弃该片段。
_NOISE_CHARS = "看过学习担心想什么哪些怎么为什么多少几次时候觉得认为知道"
_PERSON_NAMES = {"沈砚", "陆衍", "江澈", "顾小满", "王教授", "陈嘉树", "妈妈", "爸爸",
                 "父母", "朋友", "用户", "年糕", "苏晚", "苏州", "上海", "北京"}


class ConceptExpander:
    """LLM-based concept category extraction (category words only)."""

    def __init__(self, config: dict):
        retrieval_cfg = config.get("retrieval", {}) or {}
        ce_cfg = retrieval_cfg.get("concept_expand", {}) or {}
        self.enabled = bool(ce_cfg.get("enabled", False))
        self.max_chars = int(ce_cfg.get("max_chars", 30))

        if not self.enabled:
            self.client = None
            return

        dehy_cfg = config.get("dehydration", {}) or {}
        providers = config.get("llm_providers", {}) or {}
        deepseek = providers.get("deepseek", {}) or {}
        from env_config import resolve_api_key

        self.api_key = resolve_api_key(config)
        self.model = ce_cfg.get("model") or deepseek.get("model") or dehy_cfg.get("model") or "deepseek-chat"
        self.base_url = (
            ce_cfg.get("base_url")
            or deepseek.get("base_url")
            or dehy_cfg.get("base_url")
            or "https://api.deepseek.com/v1"
        )
        self.temperature = float(ce_cfg.get("temperature", 0.0))

        if self.api_key:
            self.client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=15.0,
            )
        else:
            self.client = None
            self.enabled = False

    def _clean(self, raw: str) -> str:
        """Parse顿号/逗号/空格 separated category words, drop noise."""
        t = (raw or "").strip().strip('"').strip("'")
        if t.startswith("```"):
            t = t.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        # strip a JSON-ish wrapper if the model misbehaved
        if t.startswith("[") and t.endswith("]"):
            t = t[1:-1]
        parts = [p.strip() for p in re.split(r"[、，,;；/\s]+", t) if p.strip()]
        out: list[str] = []
        seen: set[str] = set()
        for p in parts:
            if len(p) > 8:
                continue
            if p in _PERSON_NAMES:
                continue
            if any(ch in _NOISE_CHARS for ch in p):
                continue
            if p not in seen:
                seen.add(p)
                out.append(p)
        return "、".join(out)

    async def expand(self, query: str) -> str:
        """Generate category words. Returns '' if disabled or failed."""
        if not self.enabled or not self.client:
            return ""
        q = (query or "").strip()
        if len(q) < 3:
            return ""
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": CONCEPT_PROMPT},
                    {"role": "user", "content": q},
                ],
                max_tokens=80,
                temperature=self.temperature,
            )
            if not response.choices:
                return ""
            raw = (response.choices[0].message.content or "").strip()
            out = self._clean(raw)
            if out and out != q and len(out) <= 200:
                return out
            return ""
        except Exception as e:
            logger.warning(f"Concept expand failed: {e}")
            return ""
