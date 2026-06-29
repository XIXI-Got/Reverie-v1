# ============================================================
# Module: Wander Response Types (wander_types.py)
#
# Unified dataclass response models for wander, spreading activation,
# sleep bridge discovery, and unified pipeline results.
# Shared by REST API routes and MCP tools.
# All dataclasses include to_dict() for JSON serialization.
# ============================================================

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

# ── Edge type weight configuration ───────────────────────────

@dataclass
class EdgeTypeWeights:
    """Edge type weights for spreading activation propagation.

    Values configured via spreading_activation.edge_weights in config.yaml.
    All edges are treated as UNDIRECTED during BFS propagation.
    Future: add directed=True flag for chain edges.
    """
    chain_next: float = 0.6
    segment: float = 0.8
    source_shared: float = 0.6       # Started at 0.6 to observe activation heatmap first
    similarity: float = 0.7

    def to_dict(self) -> dict:
        return {
            "chain_next": self.chain_next,
            "segment": self.segment,
            "source_shared": self.source_shared,
            "similarity": self.similarity,
        }

    @classmethod
    def from_config(cls, cfg: dict) -> "EdgeTypeWeights":
        w = cfg.get("edge_weights", {}) or {}
        return cls(
            chain_next=float(w.get("chain_next", 0.6)),
            segment=float(w.get("segment", 0.8)),
            source_shared=float(w.get("source_shared", 0.6)),
            similarity=float(w.get("similarity", 0.7)),
        )


# ── Wander result types ─────────────────────────────────────

@dataclass
class WanderSeed:
    """Single seed memory selected for wander mixing."""
    item_id: str = ""
    item_type: str = "summary"       # "summary" | "event"
    title: str = ""
    category: str = ""
    interest: float = 0.5            # from custom_scores.interest
    days_idle: float = 0.0           # days since last_active or timestamp

    def to_dict(self) -> dict:
        return {
            "itemId": self.item_id,
            "itemType": self.item_type,
            "title": self.title,
            "category": self.category,
            "interest": self.interest,
            "daysIdle": self.days_idle,
        }


@dataclass
class WanderHit:
    """Single wander retrieval hit."""
    item_id: str = ""
    item_type: str = "summary"
    title: str = ""
    similarity: float = 0.0
    category: str = ""
    excerpt: str = ""                # truncated content preview
    keywords: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "itemId": self.item_id,
            "itemType": self.item_type,
            "title": self.title,
            "similarity": round(self.similarity, 4),
            "category": self.category,
            "excerpt": self.excerpt,
            "keywords": self.keywords,
        }


@dataclass
class WanderResult:
    """Complete wander() response.

    Used by: POST /api/wander  (API)
             wander() MCP tool  (MCP)
    """
    seed_ids: list[str] = field(default_factory=list)
    seeds: list[WanderSeed] = field(default_factory=list)
    hits: list[WanderHit] = field(default_factory=list)
    strategy: str = "random"          # "random" | "context_biased" | "diversity"
    multi_hop: bool = False
    hops_used: int = 0
    message: str = ""                 # status message / error explanation

    def to_dict(self) -> dict:
        return {
            "seedIds": self.seed_ids,
            "seeds": [s.to_dict() for s in self.seeds],
            "hits": [h.to_dict() for h in self.hits],
            "strategy": self.strategy,
            "multiHop": self.multi_hop,
            "hopsUsed": self.hops_used,
            "message": self.message,
        }


# ── Spreading activation result types ───────────────────────

@dataclass
class ActivationNode:
    """Single node in the activation graph."""
    item_id: str = ""
    item_type: str = "summary"
    title: str = ""
    activation: float = 0.0
    hops: int = 0
    source_paths: list[str] = field(default_factory=list)
    is_seed: bool = False
    category: str = ""

    def to_dict(self) -> dict:
        return {
            "itemId": self.item_id,
            "itemType": self.item_type,
            "title": self.title,
            "activation": round(self.activation, 4),
            "hops": self.hops,
            "sourcePaths": self.source_paths,
            "isSeed": self.is_seed,
            "category": self.category,
        }


@dataclass
class ActivationResult:
    """Complete spreading activation response.

    Used by: POST /api/spread  (API)
             spread() MCP tool   (MCP)
    """
    seeds: list[str] = field(default_factory=list)
    activated: list[ActivationNode] = field(default_factory=list)
    total_nodes: int = 0
    max_hops: int = 3
    decay_factor: float = 0.6
    adaptive_decay: bool = False
    effective_decay: float = 0.0    # actual decay used (after adaptive adjustment)
    edge_counts: dict[str, int] = field(default_factory=dict)
    diversity_reranked: bool = False

    def to_dict(self) -> dict:
        return {
            "seeds": self.seeds,
            "activated": [a.to_dict() for a in self.activated],
            "totalNodes": self.total_nodes,
            "maxHops": self.max_hops,
            "decayFactor": self.decay_factor,
            "adaptiveDecay": self.adaptive_decay,
            "effectiveDecay": round(self.effective_decay, 4),
            "edgeCounts": self.edge_counts,
            "diversityReranked": self.diversity_reranked,
        }


# ── Unified pipeline result types ───────────────────────────

@dataclass
class MergedHit:
    """Single hit from merged wander + activation scoring."""
    item_id: str = ""
    item_type: str = "summary"
    title: str = ""
    category: str = ""
    retrieval_score: float = 0.0     # BM25+cosine fusion
    activation: float = 0.0          # from spreading activation
    activation_hops: int = 0
    is_seed: bool = False
    final_score: float = 0.0
    source: str = ""                 # "retrieval" | "wander" | "activation" | "merged"
    excerpt: str = ""

    def to_dict(self) -> dict:
        return {
            "itemId": self.item_id,
            "itemType": self.item_type,
            "title": self.title,
            "category": self.category,
            "retrievalScore": round(self.retrieval_score, 4),
            "activation": round(self.activation, 4),
            "activationHops": self.activation_hops,
            "isSeed": self.is_seed,
            "finalScore": round(self.final_score, 4),
            "source": self.source,
            "excerpt": self.excerpt,
        }


@dataclass
class UnifiedWanderResult:
    """wander -> spreading activation -> merged scoring pipeline result.

    Used by: POST /api/wander/spread  (API)
    """
    wander_result: WanderResult = field(default_factory=WanderResult)
    activation_result: ActivationResult = field(default_factory=ActivationResult)
    merged: list[MergedHit] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "wander": self.wander_result.to_dict(),
            "activation": self.activation_result.to_dict(),
            "merged": [m.to_dict() for m in self.merged],
        }


# ── Sleep bridge result types ───────────────────────────────

@dataclass
class SleepBridge:
    """Single cross-temporal semantic bridge between two summary cards."""
    card_a_id: str = ""
    card_b_id: str = ""
    card_a_title: str = ""
    card_b_title: str = ""
    similarity: float = 0.0
    time_gap_days: float = 0.0
    shared_keywords: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "cardAId": self.card_a_id,
            "cardBId": self.card_b_id,
            "cardATitle": self.card_a_title,
            "cardBTitle": self.card_b_title,
            "similarity": round(self.similarity, 4),
            "timeGapDays": round(self.time_gap_days, 1),
            "sharedKeywords": self.shared_keywords,
        }


@dataclass
class SleepBridgeResult:
    """Complete sleep bridge discovery response.

    Used by: POST /api/sleep/bridges  (API)
             sleep() MCP tool         (MCP, updated response format)
    """
    bridges: list[SleepBridge] = field(default_factory=list)
    total_bridges: int = 0
    cards_scanned: int = 0
    cards_with_embedding: int = 0
    min_cosine: float = 0.55
    max_bridges: int = 20
    dry_run: bool = True
    message: str = ""

    def to_dict(self) -> dict:
        return {
            "bridges": [b.to_dict() for b in self.bridges],
            "totalBridges": self.total_bridges,
            "cardsScanned": self.cards_scanned,
            "cardsWithEmbedding": self.cards_with_embedding,
            "minCosine": self.min_cosine,
            "maxBridges": self.max_bridges,
            "dryRun": self.dry_run,
            "message": self.message,
        }


# ── Network graph (legacy-compatible bridge) ────────────────

@dataclass
class NetworkNode:
    """Lightweight node for network graph visualization."""
    id: str = ""
    name: str = ""
    type: str = "summary"            # "summary" | "event" | "chain"
    category: str = ""
    score: float = 0.0
    has_embedding: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "category": self.category,
            "score": round(self.score, 4),
            "hasEmbedding": self.has_embedding,
        }


@dataclass
class NetworkEdge:
    """Lightweight edge for network graph visualization."""
    source: str = ""
    target: str = ""
    similarity: float = 0.0
    raw_similarity: float | None = None
    kind: str = "similarity"         # "similarity" | "chain_next" | "segment" | "source_shared" | "relation" | "both"

    def to_dict(self) -> dict:
        d = {
            "source": self.source,
            "target": self.target,
            "similarity": round(self.similarity, 3),
            "kind": self.kind,
        }
        if self.raw_similarity is not None:
            d["rawSimilarity"] = round(self.raw_similarity, 3)
        return d
