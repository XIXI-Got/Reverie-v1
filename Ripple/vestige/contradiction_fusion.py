# ============================================================
# Module: Contradiction Fusion Engine (contradiction_fusion.py)
# 模块：矛盾记忆融合引擎
#
# Detects contradictory memories about the same entity, generates
# a unified fusion card that preserves the timeline.
# 检测同一实体的矛盾记忆，生成保留时间线的统一融合卡。
#
# Workflow:
#   1. Entity extraction: parse domain tags + content keywords
#   2. Contradiction detection: valence flip > 0.5, or explicit negation
#   3. Fusion prompt: LLM generates timeline-aware summary
#   4. Auto-archive: originals archived, fusion card created
# ============================================================

import re
import logging
from typing import Optional

logger = logging.getLogger("ripple.contradiction")

# ── Contradiction detection thresholds ──────────────────────────
VALENCE_FLIP_THRESHOLD = 0.4      # 正负翻转检测阈值
AROUSAL_DELTA_THRESHOLD = 0.3     # 情感强度突变阈值
MIN_CONTENT_OVERLAP = 0.15        # 内容关键词重叠最低比例

# ── Negation patterns for explicit contradiction detection ─────
NEGATION_PATTERNS = [
    r"不再.{0,10}(喜欢|爱|感兴趣|吃|喝|用)",
    r"(已经|现在).{0,5}不.{0,5}(喜欢|爱|感兴趣)",
    r"(改了|变了|反转)",
    r"(其实|实际上).{0,10}(不|没)",
    r"以前.{0,5}但.{0,5}(现在|如今|后来)",
]

# ── Fusion prompt: instructs LLM to merge contradictory memories ─
CONTRADICTION_FUSION_PROMPT = """你是一个记忆融合专家。以下是关于同一主题/实体的两条或多条记忆，它们之间存在矛盾或变化。

融合规则：
1. 按时间顺序梳理事件，保留时间线
2. 明确标注态度/事实的转变节点（例如："xx在2025年3月喜欢葡萄，2025年12月因太酸不再喜欢"）
3. 保留每条记忆的核心信息，不要删除重要细节
4. 输出格式：一行摘要（50字以内），后面可选补充细节
5. 如果记忆之间没有真正矛盾（只是不同时间点的行为记录），用"同时存在"的方式融合

输入记忆：
{memories}

请输出融合后的统一记忆卡："""


class ContradictionFusionEngine:
    """
    Detects contradictory memories and generates unified fusion cards.
    检测矛盾记忆并生成统一融合卡。
    """

    def __init__(self, config: dict | None = None):
        cfg = config or {}
        self.enabled = bool(cfg.get("enabled", True))
        self.auto_archive = bool(cfg.get("auto_archive", True))
        self.min_cluster_size = int(cfg.get("min_cluster_size", 2))

    # ── Entity extraction ──────────────────────────────────────

    def _extract_entities(self, bucket: dict) -> set[str]:
        """
        Extract entity keywords from bucket metadata and content.
        从桶的元数据和内容中提取实体关键词。
        """
        meta = bucket.get("metadata", {})
        entities: set[str] = set()

        # Domain tags are primary entity indicators
        domains = meta.get("domain", [])
        if isinstance(domains, str):
            domains = [domains]
        for d in domains:
            d = str(d).strip()
            if d and d != "未分类":
                entities.add(d)

        # domain_tags for finer granularity
        dtags = meta.get("domain_tags", [])
        if isinstance(dtags, str):
            dtags = [dtags]
        elif isinstance(dtags, list):
            for dt in dtags:
                if isinstance(dt, str):
                    entities.add(dt.strip())

        # Extract proper nouns from name
        name = str(meta.get("name", "")).strip()
        if name:
            # Split on common separators
            for part in re.split(r"[/,，、|&\s]+", name):
                part = part.strip()
                if len(part) >= 2 and not part.startswith("["):
                    entities.add(part)

        return entities

    def _content_keywords(self, content: str) -> set[str]:
        """Extract meaningful keywords from content for overlap check."""
        if not content:
            return set()
        # Simple keyword extraction: nouns and significant terms
        words = re.findall(r"[\u4e00-\u9fff\w]{2,}", str(content))
        # Filter stop-like words
        stop_like = {"一个", "这个", "那个", "我们", "他们", "因为", "所以",
                      "可以", "已经", "没有", "什么", "怎么", "或者", "还是",
                      "但是", "虽然", "如果", "就是", "the", "is", "was", "are", "not", "but"}
        return {w.lower() for w in words if w.lower() not in stop_like}

    # ── Contradiction detection ────────────────────────────────

    def _has_explicit_contradiction(self, old_content: str, new_content: str) -> bool:
        """Check if new content explicitly contradicts old content."""
        for pattern in NEGATION_PATTERNS:
            if re.search(pattern, new_content):
                # Check if the negated concept exists in old content
                negated = re.sub(r"(不|没|改|变)", "", new_content[:50])
                if any(w in old_content for w in negated.split() if len(w) >= 2):
                    return True
        return False

    def _detect_contradiction(self, older: dict, newer: dict) -> Optional[dict]:
        """
        Check if two memory buckets contradict each other.
        Returns contradiction info dict, or None if no contradiction.
        """
        older_meta = older.get("metadata", {})
        newer_meta = newer.get("metadata", {})

        # Get valence values
        try:
            older_val = float(older_meta.get("valence", 0.5))
            newer_val = float(newer_meta.get("valence", 0.5))
        except (ValueError, TypeError):
            older_val, newer_val = 0.5, 0.5

        try:
            older_arousal = float(older_meta.get("arousal", 0.3))
            newer_arousal = float(newer_meta.get("arousal", 0.3))
        except (ValueError, TypeError):
            older_arousal, newer_arousal = 0.3, 0.3

        # Check valence flip (positive ↔ negative)
        valence_delta = abs(older_val - newer_val)
        valence_flipped = (
            (older_val > 0.6 and newer_val < 0.4) or
            (older_val < 0.4 and newer_val > 0.6)
        )

        # Check content overlap
        older_kw = self._content_keywords(older.get("content", ""))
        newer_kw = self._content_keywords(newer.get("content", ""))
        if older_kw and newer_kw:
            overlap = len(older_kw & newer_kw) / max(len(older_kw | newer_kw), 1)
        else:
            overlap = 0.0

        # Check explicit negation
        explicit = self._has_explicit_contradiction(
            older.get("content", ""),
            newer.get("content", "")
        )

        # Detection logic
        is_contradiction = False
        reason = ""

        if explicit:
            is_contradiction = True
            reason = "explicit_negation"
        elif valence_flipped and valence_delta >= VALENCE_FLIP_THRESHOLD:
            is_contradiction = True
            reason = "valence_flip"
        elif valence_flipped and overlap >= MIN_CONTENT_OVERLAP:
            is_contradiction = True
            reason = "valence_flip_with_overlap"
        elif overlap >= 0.3 and abs(older_arousal - newer_arousal) >= AROUSAL_DELTA_THRESHOLD:
            is_contradiction = True
            reason = "arousal_delta_with_overlap"

        if not is_contradiction:
            return None

        return {
            "older_id": older.get("id"),
            "newer_id": newer.get("id"),
            "older_valence": older_val,
            "newer_valence": newer_val,
            "older_arousal": older_arousal,
            "newer_arousal": newer_arousal,
            "content_overlap": round(overlap, 3),
            "reason": reason,
        }

    # ── Entity clustering ──────────────────────────────────────

    def cluster_by_entity(self, buckets: list[dict]) -> dict[str, list[dict]]:
        """
        Group buckets by shared entity keywords.
        按共享实体关键词将桶分组。
        """
        if not buckets:
            return {}

        # Build entity → bucket mapping
        entity_map: dict[str, list[dict]] = {}
        for b in buckets:
            entities = self._extract_entities(b)
            for e in entities:
                if e not in entity_map:
                    entity_map[e] = []
                entity_map[e].append(b)

        # Only keep clusters with >= 2 buckets
        return {
            e: buckets
            for e, buckets in entity_map.items()
            if len(buckets) >= self.min_cluster_size
        }

    # ── Full detection pipeline ─────────────────────────────────

    def detect_contradictions(
        self, buckets: list[dict]
    ) -> dict[str, list[dict]]:
        """
        Detect all contradictions across entity clusters.
        跨实体簇检测所有矛盾。

        Returns: {entity: [contradiction_info, ...]}
        """
        if not self.enabled:
            return {}

        clusters = self.cluster_by_entity(buckets)
        if not clusters:
            return {}

        all_contradictions: dict[str, list[dict]] = {}

        for entity, cluster_buckets in clusters.items():
            # Sort by created time
            sorted_buckets = sorted(
                cluster_buckets,
                key=lambda b: str(b.get("metadata", {}).get("created", "")),
            )

            contradictions = []
            for i in range(len(sorted_buckets) - 1):
                for j in range(i + 1, len(sorted_buckets)):
                    result = self._detect_contradiction(
                        sorted_buckets[i], sorted_buckets[j]
                    )
                    if result:
                        contradictions.append(result)

            if contradictions:
                all_contradictions[entity] = contradictions

        return all_contradictions

    # ── Fusion prompt builder ──────────────────────────────────

    def build_fusion_input(self, buckets: list[dict]) -> str:
        """Build the input string for the fusion prompt."""
        parts = []
        for i, b in enumerate(buckets, 1):
            meta = b.get("metadata", {})
            name = meta.get("name", "未命名")
            created = meta.get("created", "未知")
            content = b.get("content", "")[:500]
            parts.append(f"记忆{i} [{name}] ({created}):\n{content}")
        return "\n---\n".join(parts)
