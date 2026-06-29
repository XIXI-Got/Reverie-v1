# ============================================================
# Module: Cognitive Pipeline Types (types.py)
# Ripple 管道数据类型定义
#
# 对应架构文档 §2 的数据接口，Python dataclass 实现。
# 保持与 TypeScript 接口的一一映射，所有字段均有默认值。
# ============================================================

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

# ── 情绪五维 ────────────────────────────────────────────────
# 对应 PerceptionOutput.emotionalState

@dataclass
class EmotionalState:
    """五维情绪状态。valence 改回 -1~1（Ripple 管道文档定义），保持与 PAD 模型一致。"""
    valence: float = 0.0          # -1~1, 正负向
    arousal: float = 0.5          # 0~1, 激烈程度
    dominance: float = 0.0        # -1~1, 控制感
    certainty: float = 0.5        # 0~1, 认知确定性
    social_orientation: Literal["self", "other", "object", "none"] = "none"

    def to_dict(self) -> dict:
        return {
            "valence": self.valence,
            "arousal": self.arousal,
            "dominance": self.dominance,
            "certainty": self.certainty,
            "socialOrientation": self.social_orientation,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "EmotionalState":
        return cls(
            valence=float(d.get("valence", d.get("socialOrientation", 0.0))),  # tolerate camelCase
            arousal=float(d.get("arousal", 0.5)),
            dominance=float(d.get("dominance", 0.0)),
            certainty=float(d.get("certainty", 0.5)),
            social_orientation=d.get("socialOrientation", d.get("social_orientation", "none")),
        )


# ── 感知层输出 ──────────────────────────────────────────────
# 对应 PerceptionOutput

@dataclass
class PerceptionOutput:
    emotional_state: EmotionalState = field(default_factory=EmotionalState)
    emotional_labels: list[str] = field(default_factory=list)    # 保留字段，暂不启用
    intent: Literal["question", "request", "statement", "emotional_expression", "other"] = "other"
    urgency: float = 0.0           # 0~1
    implicit_needs: list[str] = field(default_factory=list)       # ['emotional_support', 'validation', 'solution']
    uncertainty: bool = False
    contradiction: bool = False
    analysis_summary: str = ""

    def to_dict(self) -> dict:
        return {
            "emotionalState": self.emotional_state.to_dict(),
            "emotionalLabels": self.emotional_labels,
            "intent": self.intent,
            "urgency": self.urgency,
            "implicitNeeds": self.implicit_needs,
            "uncertainty": self.uncertainty,
            "contradiction": self.contradiction,
            "analysisSummary": self.analysis_summary,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "PerceptionOutput":
        es = d.get("emotionalState", d.get("emotional_state", {}))
        return cls(
            emotional_state=EmotionalState.from_dict(es) if isinstance(es, dict) else EmotionalState(),
            emotional_labels=list(d.get("emotionalLabels", d.get("emotional_labels", []))),
            intent=d.get("intent", "other"),
            urgency=float(d.get("urgency", 0.0)),
            implicit_needs=list(d.get("implicitNeeds", d.get("implicit_needs", []))),
            uncertainty=bool(d.get("uncertainty", False)),
            contradiction=bool(d.get("contradiction", False)),
            analysis_summary=str(d.get("analysisSummary", d.get("analysis_summary", ""))),
        )


# ── 决策层输出 ──────────────────────────────────────────────
# 对应 DecisionOutput

GoalOrientation = Literal["empathize", "solve", "clarify", "explore", "support", "deflect"]
ActionStrategy = Literal[
    "empathetic_listener",
    "solution_provider",
    "socratic_questioner",
    "creative_brainstormer",
    "clarification_asker",
    "silent_holder",
]


@dataclass
class DecisionOutput:
    goal_orientation: GoalOrientation = "clarify"
    action_strategy: ActionStrategy = "clarification_asker"
    strategy_reason: str = ""
    priority: float = 0.5          # 0~1, 确信度

    def to_dict(self) -> dict:
        return {
            "goalOrientation": self.goal_orientation,
            "actionStrategy": self.action_strategy,
            "strategyReason": self.strategy_reason,
            "priority": self.priority,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "DecisionOutput":
        return cls(
            goal_orientation=d.get("goalOrientation", d.get("goal_orientation", "clarify")),
            action_strategy=d.get("actionStrategy", d.get("action_strategy", "clarification_asker")),
            strategy_reason=str(d.get("strategyReason", d.get("strategy_reason", ""))),
            priority=float(d.get("priority", 0.5)),
        )


# ── 四分类 ──────────────────────────────────────────────────
# 对应 §5.1

EventCategory = Literal["personal", "technical", "opinion", "project"]


# ── 事件日志条目 ────────────────────────────────────────────
# 对应 EventLogEntry

@dataclass
class EventLogEntry:
    id: str = ""
    user_id: str = ""
    timestamp: datetime = field(default_factory=datetime.now)
    message: str = ""
    reply: str = ""
    perception: PerceptionOutput = field(default_factory=PerceptionOutput)
    decision: DecisionOutput = field(default_factory=DecisionOutput)
    category: EventCategory = "personal"
    importance: float = 0.5       # 0~1, 用于衰减和检索

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "userId": self.user_id,
            "timestamp": self.timestamp.isoformat(),
            "message": self.message,
            "reply": self.reply,
            "perception": self.perception.to_dict(),
            "decision": self.decision.to_dict(),
            "category": self.category,
            "importance": self.importance,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "EventLogEntry":
        import dateutil.parser as _dp
        ts = d.get("timestamp", "")
        try:
            timestamp = _dp.isoparse(str(ts)) if ts else datetime.now()
        except Exception:
            timestamp = datetime.now()
        return cls(
            id=str(d.get("id", "")),
            user_id=str(d.get("userId", d.get("user_id", ""))),
            timestamp=timestamp,
            message=str(d.get("message", "")),
            reply=str(d.get("reply", "")),
            perception=PerceptionOutput.from_dict(d.get("perception", {})),
            decision=DecisionOutput.from_dict(d.get("decision", {})),
            category=d.get("category", "personal"),
            importance=float(d.get("importance", 0.5)),
        )


# ── 切片摘要卡片 ────────────────────────────────────────────
# 对应 EventSummary，融合原 card_store 的卡片结构

@dataclass
class SummaryCard:
    """切片摘要卡片：从对话链切片压缩生成，保留卡片查询能力。"""
    id: str = ""
    user_id: str = ""
    chain_id: str = ""             # 来源对话链
    timestamp: datetime = field(default_factory=datetime.now)

    # 压缩内容
    title: str = ""
    summary: str = ""              # LLM 压缩摘要
    excerpt: str = ""              # 对话原文片段

    # 分类 + 关键词（用于筛选和检索）
    category: EventCategory = "personal"
    keywords: list[str] = field(default_factory=list)

    # 切片信息
    node_start: int = 0
    node_end: int = 0
    segment_group: str = ""        # 同次切片的卡片组标识
    segment_index: int = 1
    segment_total: int = 1

    importance: float = 0.5        # 0~1, 衰减权重

    # 卡片链（双向链表）
    prev_card_id: str | None = None
    next_card_id: str | None = None

    # 来源
    source_event_ids: list[str] = field(default_factory=list)

    # 主观时间
    created_tick: int | None = None

    # 当前衰减得分
    score: float = 1.0

    # 五维评分（纯注释槽 — 任何模块可写入、任何模块可读取，检索不自动消费）
    # 对应旧体系 custom_scores: interest / inspiration / openness / certainty / novelty
    # 默认值由 _ensure_custom_scores_defaults() 兜底为全部 0.5
    custom_scores: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "userId": self.user_id,
            "chainId": self.chain_id,
            "timestamp": self.timestamp.isoformat(),
            "title": self.title,
            "summary": self.summary,
            "excerpt": self.excerpt,
            "category": self.category,
            "keywords": self.keywords,
            "nodeStart": self.node_start,
            "nodeEnd": self.node_end,
            "segmentGroup": self.segment_group,
            "segmentIndex": self.segment_index,
            "segmentTotal": self.segment_total,
            "importance": self.importance,
            "prevCardId": self.prev_card_id,
            "nextCardId": self.next_card_id,
            "sourceEventIds": self.source_event_ids,
            "createdTick": self.created_tick,
            "score": self.score,
            "customScores": self.custom_scores,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "SummaryCard":
        import dateutil.parser as _dp
        ts = d.get("timestamp", "")
        try:
            timestamp = _dp.isoparse(str(ts)) if ts else datetime.now()
        except Exception:
            timestamp = datetime.now()
        return cls(
            id=str(d.get("id", "")),
            user_id=str(d.get("userId", d.get("user_id", ""))),
            chain_id=str(d.get("chainId", d.get("chain_id", ""))),
            timestamp=timestamp,
            title=str(d.get("title", "")),
            summary=str(d.get("summary", "")),
            excerpt=str(d.get("excerpt", "")),
            category=d.get("category", "personal"),
            keywords=list(d.get("keywords", d.get("topic_labels", []))),
            node_start=int(d.get("nodeStart", d.get("node_start", 0))),
            node_end=int(d.get("nodeEnd", d.get("node_end", 0))),
            segment_group=str(d.get("segmentGroup", d.get("segment_group", ""))),
            segment_index=int(d.get("segmentIndex", d.get("segment_index", 1))),
            segment_total=int(d.get("segmentTotal", d.get("segment_total", 1))),
            importance=float(d.get("importance", 0.5)),
            prev_card_id=d.get("prevCardId", d.get("prev_card_id")),
            next_card_id=d.get("nextCardId", d.get("next_card_id")),
            source_event_ids=list(d.get("sourceEventIds", d.get("source_event_ids", []))),
            created_tick=d.get("createdTick", d.get("created_tick")),
            score=float(d.get("score", 1.0)),
            custom_scores=d.get("customScores", d.get("custom_scores", {})),
        )


# ── 五维评分默认值兜底（零成本注释槽）───────────────────────
# 与旧 bucket_manager._ensure_custom_scores_defaults 语义一致，
# 但不再用于检索加权——仅供任何模块自由读写。

SCORE_DIMENSIONS = ("interest", "inspiration", "openness", "certainty", "novelty")
SCORE_DEFAULTS: dict[str, float | str] = {
    "interest": 0.5,
    "inspiration": 0.5,
    "openness": 0.5,
    "certainty": 0.5,
    "novelty": 0.5,
    "source_type": "legacy",
}


def _migrate_legacy_custom_scores(cs: dict) -> dict:
    """映射已废弃的旧维度 key → 新 key。"""
    out = dict(cs)
    if "inspiration" not in out and out.get("want_to_discuss") is not None:
        out["inspiration"] = out["want_to_discuss"]
    if "openness" not in out and out.get("personal_relevance") is not None:
        out["openness"] = out["personal_relevance"]
    return out


def ensure_custom_scores_defaults(cs: dict | None) -> dict:
    """
    保证 custom_scores 五维完整 + 旧 key 迁移。
    纯注释槽兜底：缺失维度填 0.5，数值 clamp 到 0~1。
    任何模块读取 custom_scores 前应调用此函数。
    """
    if not isinstance(cs, dict):
        cs = {}
    cs = _migrate_legacy_custom_scores(cs)
    result = {}
    for k, default_val in SCORE_DEFAULTS.items():
        if k not in cs:
            result[k] = default_val
        else:
            v = cs[k]
            if k == "source_type":
                result[k] = str(v) if isinstance(v, (str, int)) else "legacy"
            else:
                try:
                    result[k] = max(0.0, min(1.0, float(v)))
                except (TypeError, ValueError):
                    result[k] = default_val
    # Pass through extra keys (confidence, feedback_score, category, language, etc.)
    for k, v in cs.items():
        if k in SCORE_DEFAULTS:
            continue
        result[k] = v
    return result


# ── 项目状态 ────────────────────────────────────────────────
# 对应 ProjectState

@dataclass
class ProjectState:
    name: str = ""
    focus: str | None = None      # 当前卡点或目标
    last_mentioned: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "focus": self.focus,
            "lastMentioned": self.last_mentioned.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ProjectState":
        import dateutil.parser as _dp
        lm = d.get("lastMentioned", d.get("last_mentioned", ""))
        try:
            last_mentioned = _dp.isoparse(str(lm)) if lm else datetime.now()
        except Exception:
            last_mentioned = datetime.now()
        return cls(
            name=str(d.get("name", "")),
            focus=d.get("focus") or None,
            last_mentioned=last_mentioned,
        )


# ── 待办项 ──────────────────────────────────────────────────

@dataclass
class TodoItem:
    content: str = ""
    source: str = ""               # 哪次对话提取的（event_id）
    timestamp: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict:
        return {
            "content": self.content,
            "source": self.source,
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "TodoItem":
        import dateutil.parser as _dp
        ts = d.get("timestamp", "")
        try:
            timestamp = _dp.isoparse(str(ts)) if ts else datetime.now()
        except Exception:
            timestamp = datetime.now()
        return cls(
            content=str(d.get("content", "")),
            source=str(d.get("source", "")),
            timestamp=timestamp,
        )


# ── 印象记忆 / 用户画像 ─────────────────────────────────────
# 对应 ImpressionMemory

CommunicationStyle = Literal["direct", "detailed", "casual", "formal"]


@dataclass
class ImpressionMemory:
    user_id: str = ""

    # 稳定属性
    occupation: str | None = None
    communication_style: CommunicationStyle | None = None
    core_values: list[str] = field(default_factory=list)
    recurring_topics: list[str] = field(default_factory=list)

    # 技术画像
    tech_stack: list[str] = field(default_factory=list)
    experience_level: str | None = None

    # 项目状态
    current_project: ProjectState | None = None

    # 待办（最多 5 条）
    pending_todos: list[TodoItem] = field(default_factory=list)

    # 元数据
    last_updated: datetime = field(default_factory=datetime.now)
    confidence_scores: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "userId": self.user_id,
            "occupation": self.occupation,
            "communicationStyle": self.communication_style,
            "coreValues": self.core_values,
            "recurringTopics": self.recurring_topics,
            "techStack": self.tech_stack,
            "experienceLevel": self.experience_level,
            "currentProject": self.current_project.to_dict() if self.current_project else None,
            "pendingTodos": [t.to_dict() for t in self.pending_todos],
            "lastUpdated": self.last_updated.isoformat(),
            "confidenceScores": self.confidence_scores,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ImpressionMemory":
        import dateutil.parser as _dp
        lu = d.get("lastUpdated", d.get("last_updated", ""))
        try:
            last_updated = _dp.isoparse(str(lu)) if lu else datetime.now()
        except Exception:
            last_updated = datetime.now()
        cp = d.get("currentProject", d.get("current_project"))
        todos_raw = d.get("pendingTodos", d.get("pending_todos", []))
        return cls(
            user_id=str(d.get("userId", d.get("user_id", ""))),
            occupation=d.get("occupation"),
            communication_style=d.get("communicationStyle", d.get("communication_style")),
            core_values=list(d.get("coreValues", d.get("core_values", []))),
            recurring_topics=list(d.get("recurringTopics", d.get("recurring_topics", []))),
            tech_stack=list(d.get("techStack", d.get("tech_stack", []))),
            experience_level=d.get("experienceLevel", d.get("experience_level")),
            current_project=ProjectState.from_dict(cp) if isinstance(cp, dict) else None,
            pending_todos=[TodoItem.from_dict(t) for t in (todos_raw or [])],
            last_updated=last_updated,
            confidence_scores=dict(d.get("confidenceScores", d.get("confidence_scores", {}))),
        )


# ── 检索结果包装 ────────────────────────────────────────────

@dataclass
class SearchResult:
    """统一检索结果包装。score 由 decay_manager 计算得出。"""
    entry: EventLogEntry | SummaryCard
    score: float = 0.0
    source: Literal["event", "summary"] = "event"

    def to_dict(self) -> dict:
        return {
            "entry": self.entry.to_dict(),
            "score": self.score,
            "source": self.source,
        }
