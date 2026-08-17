# ============================================================
# Module: Cognitive Pipeline Types (types.py)
# Ember 管道数据类型定义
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
    """五维情绪状态。valence 改回 -1~1（Ember 管道文档定义），保持与 PAD 模型一致。"""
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

    # 稳定属性（生活事实）
    name: str | None = None           # 用户名字
    age: str | None = None            # 年龄（字符串，允许"30"或"30岁"）
    gender: str | None = None         # 性别
    occupation: str | None = None
    residence: str | None = None      # 居住地
    relationships: list[str] = field(default_factory=list)  # 关系（如 "周言(男友)"）
    pets: list[str] = field(default_factory=list)           # 宠物
    communication_style: CommunicationStyle | None = None
    core_values: list[str] = field(default_factory=list)
    recurring_topics: list[str] = field(default_factory=list)

    # 自然语言正文（注入上下文用，非检索打分字段）
    content: str | None = None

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
            "name": self.name,
            "age": self.age,
            "gender": self.gender,
            "occupation": self.occupation,
            "residence": self.residence,
            "relationships": self.relationships,
            "pets": self.pets,
            "communicationStyle": self.communication_style,
            "coreValues": self.core_values,
            "recurringTopics": self.recurring_topics,
            "content": self.content,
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
            name=d.get("name"),
            age=d.get("age"),
            gender=d.get("gender"),
            occupation=d.get("occupation"),
            residence=d.get("residence"),
            relationships=list(d.get("relationships", [])),
            pets=list(d.get("pets", [])),
            communication_style=d.get("communicationStyle", d.get("communication_style")),
            core_values=list(d.get("coreValues", d.get("core_values", []))),
            recurring_topics=list(d.get("recurringTopics", d.get("recurring_topics", []))),
            content=d.get("content"),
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
    """统一检索结果包装。"""
    entry: EventLogEntry
    score: float = 0.0
    source: Literal["event"] = "event"

    def to_dict(self) -> dict:
        return {
            "entry": self.entry.to_dict(),
            "score": self.score,
            "source": self.source,
        }
