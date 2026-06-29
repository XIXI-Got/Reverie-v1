# ============================================================
# Module: Category Manager (category_manager.py)
# 四分类判断：规则优先 + LLM 兜底
#
# 四分类：
#   personal   — 涉及个人经历、感受、生活
#   technical  — 涉及编程、工具、技术方案
#   opinion    — 涉及价值观、看法、立场
#   project    — 涉及当前项目/任务/待办
#
# 对应架构文档 §5.1 分类判断逻辑。
# ============================================================

from __future__ import annotations

import json
import logging
import os
import re
from typing import Optional

from ripple_types import EventCategory, PerceptionOutput

logger = logging.getLogger("ripple.category")

# ── 规则关键词（硬覆盖常见场景）──────────────────────────────

PROJECT_KEYWORDS = {
    "项目", "在做", "卡在", "开发", "这个功能", "上线", "迭代",
    "进度", "deadline", "部署", "发布", "测试", "bug", "修好了",
    "完成了", "下一步", "todo", "待办", "需求", "排期",
}

TECHNICAL_KEYWORDS = {
    "代码", "编程", "api", "接口", "数据库", "sql", "python",
    "javascript", "typescript", "react", "vue", "docker", "部署",
    "服务器", "算法", "架构", "设计模式", "性能", "优化", "报错",
    "怎么实现", "怎么写", "怎么配置", "npm", "pip", "git",
    "cursor", "mcp", "嵌入", "模型", "llm", "openai",
    "deepseek", "gpt", "claude", "prompt", "token",
}

OPINION_KEYWORDS = {
    "我觉得", "我认为", "我的观点", "我的看法", "我不喜欢",
    "我喜欢", "我觉得不好", "价值观", "立场", "态度",
    "应该", "不应该", "更好的做法", "正确的", "错误的",
    "有意义", "没意义", "有趣", "无聊",
}

PERSONAL_SIGNALS = {
    "我", "我的", "自己", "感觉", "心情", "情绪", "难过",
    "开心", "焦虑", "累", "压力", "生活", "朋友", "家人",
    "今天", "昨天", "早上", "晚上", "经历", "回忆",
}


def _keyword_hit(text: str, keywords: set[str]) -> int:
    """统计 text 中关键词命中次数。"""
    text_lower = text.lower()
    return sum(1 for kw in keywords if kw.lower() in text_lower)


def _contains_emotion(perception: Optional[PerceptionOutput]) -> bool:
    """判断是否包含明显情绪信号。"""
    if perception is None:
        return False
    # 高唤醒 + 非中性 valence
    return perception.emotional_state.arousal > 0.5 and abs(perception.emotional_state.valence) > 0.3


# ── 规则优先分类 ────────────────────────────────────────────

def classify_by_rules(message: str, perception: Optional[PerceptionOutput] = None) -> Optional[EventCategory]:
    """
    规则优先分类。能明确判断时直接返回，否则返回 None 走 LLM 兜底。
    
    优先级（从高到低）：
      1. project — 明确项目/任务关键词
      2. technical — 技术方案/工具/代码
      3. opinion — 价值观/立场/观点
      4. personal — 个人经历/感受
      5. None — 无法判定
    """
    if not message or not message.strip():
        return None

    text = message.strip()

    # 1. project：命中项目关键词 + 可能附带 urgency/intent 信息
    proj_hits = _keyword_hit(text, PROJECT_KEYWORDS)
    if proj_hits >= 2:
        return "project"
    if proj_hits >= 1 and perception and perception.intent in ("request", "statement"):
        return "project"

    # 2. technical：技术关键词高命中
    tech_hits = _keyword_hit(text, TECHNICAL_KEYWORDS)
    if tech_hits >= 3:
        return "technical"
    if tech_hits >= 1 and perception and perception.intent == "question":
        return "technical"

    # 3. opinion：显式观点表达
    op_hits = _keyword_hit(text, OPINION_KEYWORDS)
    if op_hits >= 2:
        return "opinion"
    if perception and perception.uncertainty and _keyword_hit(text, {"应该", "不应该", "我觉得"}) >= 1:
        return "opinion"

    # 4. personal：情绪信号 + 个人相关
    if _contains_emotion(perception):
        return "personal"
    personal_hits = _keyword_hit(text, PERSONAL_SIGNALS)
    if personal_hits >= 3:
        return "personal"

    # 5. 无法判定 → 走 LLM
    return None


# ── LLM 兜底 ───────────────────────────────────────────────

CLASSIFY_PROMPT = """判断以下对话属于哪个类别。只输出类别名称，不要任何解释。

类别：
- personal: 涉及个人经历、感受、生活
- technical: 涉及编程、工具、技术方案  
- opinion: 涉及价值观、看法、立场
- project: 涉及当前项目、任务、待办

消息：{message}

类别："""


async def classify_by_llm(
    message: str,
    perception: Optional[PerceptionOutput] = None,
    *,
    model: str = "deepseek-chat",
    base_url: str = "https://api.deepseek.com/v1",
    api_key: str | None = None,
    temperature: float = 0.1,
    max_tokens: int = 64,
) -> EventCategory:
    """LLM 兜底分类。调用 DeepSeek API 判断类别。"""
    try:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(
            api_key=api_key or os.environ.get("REVERIE_API_KEY", ""),
            base_url=base_url,
        )

        prompt = CLASSIFY_PROMPT.format(message=message[:2000])

        resp = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature,
            max_tokens=max_tokens,
        )

        raw = (resp.choices[0].message.content or "").strip().lower()

        # 提取类别
        valid: set[str] = {"personal", "technical", "opinion", "project"}
        for cat in valid:
            if cat in raw:
                return cat  # type: ignore[return-value]

        logger.warning(f"category LLM returned unknown: {raw[:100]}, falling back to personal")
        return "personal"

    except Exception as e:
        logger.warning(f"category LLM fallback failed: {e}, defaulting to personal")
        return "personal"


# ── 重要性计算 ──────────────────────────────────────────────

def calc_importance(
    message: str,
    perception: Optional[PerceptionOutput] = None,
    category: Optional[EventCategory] = None,
) -> float:
    """
    根据感知结果计算事件重要性 (0~1)。

    因素：
      - urgency 高 → 重要
      - emotional arousal 高 → 重要（情感事件难忘）
      - 消息长度适中 → 信息量充足
      - project/technical → 基础分略高
    """
    score = 0.5  # 基线

    if perception:
        # urgency 贡献：0~0.3
        score += perception.urgency * 0.3
        # 情绪强度贡献：0~0.15
        score += perception.emotional_state.arousal * 0.15
        # 矛盾/不确定 → 略增重要性（值得记住）
        if perception.contradiction:
            score += 0.05
        if perception.uncertainty and perception.urgency > 0.5:
            score += 0.05

    # 内容长度（50~500 字符的消息信息量最大）
    msg_len = len(message)
    if 50 <= msg_len <= 500:
        score += 0.05
    elif msg_len > 1000:
        score += 0.08

    # 类别基础分
    cat_bonus = {
        "project": 0.10,
        "technical": 0.08,
        "opinion": 0.05,
        "personal": 0.03,
    }
    score += cat_bonus.get(category or "personal", 0.0)

    return round(max(0.0, min(1.0, score)), 4)


# ── 统一分类入口 ────────────────────────────────────────────

async def categorize_event(
    message: str,
    perception: Optional[PerceptionOutput] = None,
    *,
    use_llm_fallback: bool = True,
    model: str = "deepseek-chat",
    base_url: str = "https://api.deepseek.com/v1",
    api_key: str | None = None,
) -> tuple[EventCategory, float]:
    """
    分类 + 重要性计算一体入口。

    返回 (category, importance)。
    """
    # 1. 规则优先
    category = classify_by_rules(message, perception)

    # 2. LLM 兜底
    if category is None and use_llm_fallback:
        category = await classify_by_llm(
            message, perception,
            model=model, base_url=base_url, api_key=api_key,
        )
    elif category is None:
        category = "personal"  # 最终 fallback

    # 3. 计算重要性
    importance = calc_importance(message, perception, category)

    return category, importance
