# ============================================================
# Module: LLM analyzer client (dehydrator.py)
# 模块：LLM 分析客户端（历史名 dehydrator，桶脱水/合并已退役）
#
# Capabilities:
# 能力：
#   1. Analyze: auto-analyze content for domain/emotion/tags (card hold path)
#      打标：自动分析内容，输出主题域/情感坐标/标签（卡片 hold 路径）
#   2. Digest: split long notes into independent entries (card grow path)
#      拆分：把长文本拆成多条独立记忆（卡片 grow 路径）
#   3. Contextualizer: context blurb for chunk embeddings (/api/contextualize)
#      上下文化：为记忆块生成上下文摘要
#   Also exposes .client / .model for persona_analyzer / persona_calibration.
#
# Operating mode: API only — OpenAI-compatible API (DeepSeek/Ollama/LM Studio/vLLM/Gemini etc.)
# 工作模式：仅 API，通过 OpenAI 兼容客户端调用 LLM
#
# Depended on by: routers/deps.py, memory_service.py, routers/memories.py,
#                 persona_analyzer.py, persona_calibration.py
# ============================================================


import json
import logging

from openai import AsyncOpenAI

logger = logging.getLogger("ember.dehydrator")


# --- Diary digest prompt: split daily notes into independent memory entries ---
# --- 日记整理提示词：把一大段日常拆分成多个独立记忆条目 ---
DIGEST_PROMPT = """你是一个日记整理专家。用户会发送一段包含今天各种事情的文本（可能很杂乱），请你将其拆分成多个独立的记忆条目。

整理规则：
1. 每个条目应该是一个独立的主题/事件（不要混在一起）
2. 为每个条目自动分析元数据
3. 去除无意义的口水话和重复信息，保留核心内容
4. 同一主题的零散信息应合并为一个条目
5. 如果有待办事项，单独提取为一个条目
6. 单个条目内容不少于50字，过短的零碎信息合并到最相关的条目中
7. 总条目数控制在 2~6 个，避免过度碎片化
8. 在 content 中对人名、地名、专有名词用 [[双链]] 标记（如 [[婷易]]、[[Obsidian]]），普通词汇不要加

输出格式（纯 JSON 数组，无其他内容）：
[
  {
    "name": "条目标题（10字以内）",
    "content": "整理后的内容",
    "domain": ["主题域1"],
    "valence": 0.7,
    "arousal": 0.4,
    "tags": ["核心词1", "核心词2", "扩展词1", "扩展词2"],
    "importance": 5
  }
]

tags 生成规则：先从原文精准提取 3~5 个核心词，再引申扩展 5~8 个语义相关词（近义词、上位词、关联场景词），合并为一个数组。

主题域可选（选最精确的 1~2 个，只选真正相关的）：
  日常: ["饮食", "穿搭", "出行", "居家", "购物"]
  人际: ["家庭", "恋爱", "友谊", "社交"]
  成长: ["工作", "学习", "考试", "求职"]
  身心: ["健康", "心理", "睡眠", "运动"]
  兴趣: ["游戏", "影视", "音乐", "阅读", "创作", "手工"]
  数字: ["编程", "AI", "硬件", "网络"]
  事务: ["财务", "计划", "待办"]
  内心: ["情绪", "回忆", "梦境", "自省"]
importance: 1-10，根据内容重要程度判断
valence: 0~1（0=消极, 0.5=中性, 1=积极）
arousal: 0~1（0=平静, 0.5=普通, 1=激动）"""


# --- Auto-tagging prompt: analyze content for domain and emotion coords ---
# --- 自动打标提示词：分析内容的主题域和情感坐标 ---
ANALYZE_PROMPT = """你是一个内容分析器。请分析以下文本，输出结构化的元数据。

分析规则：
1. domain（主题域）：选最精确的 1~2 个，只选真正相关的
   日常: ["饮食", "穿搭", "出行", "居家", "购物"]
   人际: ["家庭", "恋爱", "友谊", "社交"]
   成长: ["工作", "学习", "考试", "求职"]
   身心: ["健康", "心理", "睡眠", "运动"]
   兴趣: ["游戏", "影视", "音乐", "阅读", "创作", "手工"]
   数字: ["编程", "AI", "硬件", "网络"]
   事务: ["财务", "计划", "待办"]
   内心: ["情绪", "回忆", "梦境", "自省"]
2. valence（情感效价）：0.0~1.0，0=极度消极 → 0.5=中性 → 1.0=极度积极
3. arousal（情感唤醒度）：0.0~1.0，0=非常平静 → 0.5=普通 → 1.0=非常激动
4. tags（关键词标签）：分两步生成，合并为一个数组：
   第一步—精准提取：从原文抽取 3~5 个真正的核心词，不泛化、不遗漏
   第二步—引申扩展：自动补充 8~10 个与当前场景语义相关的词，包括近义词、上位词、关联场景词、用户可能用不同措辞搜索的词
   两步合并为一个 tags 数组，总计 10~15 个
5. suggested_name（建议桶名）：10字以内的简短标题
6. 在 tags 和 suggested_name 中不要使用 [[]] 双链标记

输出格式（纯 JSON，无其他内容）：
{
  "domain": ["主题域1", "主题域2"],
  "valence": 0.7,
  "arousal": 0.4,
  "tags": ["核心词1", "核心词2", "扩展词1", "扩展词2", "..."],
  "suggested_name": "简短标题"
}"""


# --- Contextualizer prompt: generates context blurb for late chunking ---
# --- 上下文化提示词：为记忆块生成上下文摘要用于 embedding ---
CONTEXTUALIZER_PROMPT = """你是Reverie记忆系统的上下文分析助手。请为一段对话片段生成简短的记忆上下文摘要。

## 对话窗口（该片段之前的对话）：
{context_window}

## 当前记忆片段：
{chunk_content}

## 要求
请用30-60字的中文说明该片段的主题：
- 描述了什么样的信息（职业信息/人际关系/地点/计划/事件/偏好等）
- 对关键实体（人名、地名、职业、兴趣等）做明确标注说明
  例如：如果提到"UX设计师"，应标注"指用户职业/专业领域"，
  而不是只重复"UX设计师"这个词
- 不要引用原文，只提供摘要和定位信息

只输出纯文本摘要，不需要任何标点符号。不要解释。不要markdown标记。"""

CONTEXTUALIZER_PROMPT_SHORT = """你是Reverie记忆系统的上下文分析助手。请为一段对话片段生成简短的记忆上下文摘要。

## 当前记忆片段：
{chunk_content}

## 要求
请用20-40字的中文说明该片段的主题类别和关键实体标注。
只输出纯文本摘要。不要解释。不要markdown标记。"""


class Dehydrator:
    """
    LLM content analyzer (analyze / digest / contextualize).
    API-only: public methods require a working LLM API; when ``enabled`` is
    false they return safe defaults without calling the API.
    LLM 内容分析器：自动打标 / 拆分 / 上下文化。
    仅走 API；enabled=false 时返回安全默认值，不调用 API。
    """

    def __init__(self, config: dict):
        # --- Phase 2: optional bypass (default false = no LLM calls at all) ---
        dehy_bypass = config.get("dehydrator", {})
        self.enabled = bool(dehy_bypass.get("enabled", False))

        # --- Read dehydration API config / 读取脱水 API 配置 ---
        dehy_cfg = config.get("dehydration", {})
        from env_config import resolve_api_key
        self.api_key = resolve_api_key(config)
        self.model = dehy_cfg.get("model", "deepseek-chat")
        self.base_url = dehy_cfg.get("base_url", "https://api.deepseek.com/v1")
        self.max_tokens = dehy_cfg.get("max_tokens", 1024)
        self.temperature = dehy_cfg.get("temperature", 0.1)

        # --- API availability / 是否有可用的 API ---
        self.api_available = bool(self.api_key)

        # --- Initialize OpenAI-compatible client ---
        # --- 初始化 OpenAI 兼容客户端 ---
        if self.api_available:
            self.client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=60.0,
            )
        else:
            self.client = None

    # ---------------------------------------------------------
    # Auto-tagging: analyze content for domain + emotion + tags
    # 自动打标：分析内容，输出主题域 + 情感坐标 + 标签
    # Called by server.py when storing new memories
    # 存新记忆时由 server.py 调用
    # ---------------------------------------------------------
    async def analyze(self, content: str) -> dict:
        """
        Analyze content and return structured metadata.
        分析内容，返回结构化元数据。

        Returns: {"domain", "valence", "arousal", "tags", "suggested_name"}
        Phase 2: if dehydrator.enabled=false, return safe defaults (no LLM call).
        """
        if not content or not content.strip():
            return self._default_analysis()

        if not self.enabled:
            # bypass: no API, use defaults (hold/grow will still work)
            return self._default_analysis()

        # --- API analyze (no local fallback) ---
        if not self.api_available:
            raise RuntimeError("脱水 API 不可用，请检查 config.yaml 中的 dehydration 配置")
        try:
            result = await self._api_analyze(content)
            if result:
                return result
            raise RuntimeError("API 打标返回空结果")
        except RuntimeError:
            raise
        except Exception as e:
            raise RuntimeError(f"API 打标失败，请检查 API 连接: {e}") from e

    # ---------------------------------------------------------
    # API call: auto-tagging
    # API 调用：自动打标
    # ---------------------------------------------------------
    async def _api_analyze(self, content: str) -> dict:
        """
        Call LLM API for content analysis / tagging.
        调用 LLM API 执行内容分析打标。
        """
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": ANALYZE_PROMPT},
                {"role": "user", "content": content[:2000]},
            ],
            max_tokens=256,
            temperature=0.1,
        )
        if not response.choices:
            return self._default_analysis()
        raw = response.choices[0].message.content or ""
        if not raw.strip():
            return self._default_analysis()
        return self._parse_analysis(raw)

    # ---------------------------------------------------------
    # Parse API JSON response with safety checks
    # 解析 API 返回的 JSON，做安全校验
    # Ensure valence/arousal in 0~1, domain/tags valid
    # ---------------------------------------------------------
    def _parse_analysis(self, raw: str) -> dict:
        """
        Parse and validate API tagging result.
        解析并校验 API 返回的打标结果。
        """
        try:
            # Handle potential markdown code block wrapping
            # 处理可能的 markdown 代码块包裹
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0]
            result = json.loads(cleaned)
        except (json.JSONDecodeError, IndexError, ValueError):
            logger.warning(f"API tagging JSON parse failed / JSON 解析失败: {raw[:200]}")
            return self._default_analysis()

        if not isinstance(result, dict):
            return self._default_analysis()

        # --- Validate and clamp value ranges / 校验并钳制数值范围 ---
        try:
            valence = max(0.0, min(1.0, float(result.get("valence", 0.5))))
            arousal = max(0.0, min(1.0, float(result.get("arousal", 0.3))))
        except (ValueError, TypeError):
            valence, arousal = 0.5, 0.3

        return {
            "domain": result.get("domain", ["未分类"])[:3],
            "valence": valence,
            "arousal": arousal,
            "tags": result.get("tags", [])[:15],
            "suggested_name": str(result.get("suggested_name", ""))[:20],
        }

    # ---------------------------------------------------------
    # Default analysis result (empty content or total failure)
    # 默认分析结果（内容为空或完全失败时用）
    # ---------------------------------------------------------
    def _default_analysis(self) -> dict:
        """
        Return default neutral analysis result.
        返回默认的中性分析结果。
        """
        return {
            "domain": ["未分类"],
            "valence": 0.5,
            "arousal": 0.3,
            "tags": [],
            "suggested_name": "",
        }

    # ---------------------------------------------------------
    # Diary digest: split daily notes into independent memory entries
    # 日记整理：把一大段日常拆分成多个独立记忆条目
    # For the "grow" tool — "dump a day's content and it gets organized"
    # 给 grow 工具用，"一天结束发一坨内容"靠这个
    # ---------------------------------------------------------
    async def digest(self, content: str) -> list[dict]:
        """
        Split a large chunk of daily content into independent memory entries.
        将一大段日常内容拆分成多个独立记忆条目。

        Returns: [{"name", "content", "domain", "valence", "arousal", "tags", "importance"}, ...]
        Phase 2: if disabled, return single-item wrapper (the long-content chunk split in BM will handle further splitting).
        """
        if not content or not content.strip():
            return []

        if not self.enabled:
            # bypass: return as one item; BM.create will auto-chunk if >max_chars
            return [{
                "name": "",
                "content": content,
                "domain": ["未分类"],
                "valence": 0.5,
                "arousal": 0.3,
                "tags": [],
                "importance": 5,
            }]

        # --- API digest (no local fallback) ---
        if not self.api_available:
            raise RuntimeError("脱水 API 不可用，请检查 config.yaml 中的 dehydration 配置")
        try:
            result = await self._api_digest(content)
            if result:
                return result
            raise RuntimeError("API 日记整理返回空结果")
        except RuntimeError:
            raise
        except Exception as e:
            raise RuntimeError(f"API 日记整理失败，请检查 API 连接: {e}") from e

    # ---------------------------------------------------------
    # API call: diary digest
    # API 调用：日记整理
    # ---------------------------------------------------------
    async def _api_digest(self, content: str) -> list[dict]:
        """
        Call LLM API for diary organization.
        调用 LLM API 执行日记整理。
        """
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": DIGEST_PROMPT},
                {"role": "user", "content": content[:5000]},
            ],
            max_tokens=2048,
            temperature=0.0,
        )
        if not response.choices:
            return []
        raw = response.choices[0].message.content or ""
        if not raw.strip():
            return []
        return self._parse_digest(raw)

    # ---------------------------------------------------------
    # Parse diary digest result with safety checks
    # 解析日记整理结果，做安全校验
    # ---------------------------------------------------------
    def _parse_digest(self, raw: str) -> list[dict]:
        """
        Parse and validate API diary digest result.
        解析并校验 API 返回的日记整理结果。
        """
        try:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0]
            items = json.loads(cleaned)
        except (json.JSONDecodeError, IndexError, ValueError):
            logger.warning(f"Diary digest JSON parse failed / JSON 解析失败: {raw[:200]}")
            return []

        if not isinstance(items, list):
            return []

        validated = []
        for item in items:
            if not isinstance(item, dict) or not item.get("content"):
                continue
            try:
                importance = max(1, min(10, int(item.get("importance", 5))))
            except (ValueError, TypeError):
                importance = 5
            try:
                valence = max(0.0, min(1.0, float(item.get("valence", 0.5))))
                arousal = max(0.0, min(1.0, float(item.get("arousal", 0.3))))
            except (ValueError, TypeError):
                valence, arousal = 0.5, 0.3

            validated.append({
                "name": str(item.get("name", ""))[:20],
                "content": str(item.get("content", "")),
                "domain": item.get("domain", ["未分类"])[:3],
                "valence": valence,
                "arousal": arousal,
                "tags": item.get("tags", [])[:15],
                "importance": importance,
            })
        return validated

    # ---------------------------------------------------------
    # T4: Contextualizer — generate context blurb for late chunking
    # T4: 上下文化器 — 为记忆块生成上下文摘要
    # ---------------------------------------------------------
    async def run_contextualizer(
        self,
        context_window: str,
        chunk_content: str,
        chunking_config: dict,
    ) -> str:
        """
        Generate a short context blurb (30-60 chars) for a chunk using its
        surrounding conversation context. Used by contextual chunk_mode.

        Supports two providers:
        - litellm: OpenAI-compatible remote API (via AsyncOpenAI client)
        - ollama_local: local Ollama /api/chat endpoint with qwen2:7b

        Returns empty string on failure (caller should fall back to content-only).
        """
        if not chunk_content or not chunk_content.strip():
            return ""

        ctx_empty = not context_window or not context_window.strip()
        provider = str(chunking_config.get("provider", "litellm")).strip().lower()
        ctx_model = str(chunking_config.get("contextualizer_model", "deepseek-chat"))

        if ctx_empty:
            prompt = CONTEXTUALIZER_PROMPT_SHORT.format(chunk_content=chunk_content[:2000])
        else:
            prompt = CONTEXTUALIZER_PROMPT.format(
                context_window=context_window[:3000],
                chunk_content=chunk_content[:2000],
            )

        try:
            if provider == "ollama_local":
                return await self._contextualizer_ollama(prompt)
            else:
                return await self._contextualizer_litellm(prompt, ctx_model)
        except Exception as e:
            logger.warning(f"run_contextualizer failed (provider={provider}): {e}")
            return ""

    async def _contextualizer_litellm(self, prompt: str, model: str) -> str:
        """Call contextualizer via OpenAI-compatible API (LiteLLM path)."""
        if not self.api_available:
            logger.warning("contextualizer litellm: no API key available")
            return ""
        response = await self.client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=128,
            temperature=0.1,
        )
        if response.choices:
            text = (response.choices[0].message.content or "").strip()
            return text[:120] if text else ""
        return ""

    async def _contextualizer_ollama(self, prompt: str) -> str:
        """Call contextualizer via local Ollama /api/chat (qwen2:7b)."""
        import httpx
        ollama_url = "http://localhost:11434/api/chat"
        payload = {
            "model": "qwen2:7b",
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "options": {"temperature": 0.1, "num_predict": 128},
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(ollama_url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                msg = data.get("message", {})
                text = (msg.get("content") or "").strip()
                return text[:120] if text else ""
        except Exception as e:
            logger.warning(f"contextualizer ollama call failed: {e}")
            return ""
