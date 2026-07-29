# ============================================================
# Module: Ingest Engine (ingest_engine.py) — Phase 6
# 模块：外部知识/新闻摄取引擎
#
# Pure ingestion channel for external systems (RSS, news APIs, scripts,
# n8n, Make, cron jobs, etc.) to push knowledge into Reverie.
#
# Design commitments:
# - No LLM calls inside ingest path (bypasses dehydrator.analyze/digest).
#   Uses safe defaults + optional caller-provided custom_scores.
# - Reuses Phase 2 chunk hierarchical storage (BM.create auto-splits >max_chars).
# - Always fills custom_scores defaults via BucketManager.
# - Always generates embeddings for the stored content (short or each chunk part).
# - Returns stable shape for API consumers: {bucket_id, chunk_count, status, ...}
# - Failures return {"status": "error", ...} — never raise to caller.
# - News (or any "news" domain) are excluded from personal recall/sleep flows
#   (enforced in server.py breath/recall + sleep.py, not here).
#
# Endpoint exposed via server.py @mcp.custom_route("/ingest", methods=["POST"])
# when the MCP server runs in HTTP mode (REVERIE_TRANSPORT=streamable-http).
# ============================================================

import logging
from typing import Any, Optional

from bucket_manager import BucketManager
from embedding_engine import EmbeddingEngine

logger = logging.getLogger("reverie.ingest")


class IngestEngine:
    """
    Phase 6: External knowledge ingestion (news, articles, docs).
    外部知识摄取：零 LLM、自动分层 chunk、补全 custom_scores、写 embedding。

    典型调用者：外部定时任务、RSS 桥接、Claude Code / Cursor 规则等。
    """

    def __init__(
        self,
        config: dict,
        bucket_mgr: BucketManager,
        embedding_engine: EmbeddingEngine,
    ):
        self.config = config or {}
        self.bucket_mgr = bucket_mgr
        self.embedding_engine = embedding_engine

    async def ingest(
        self,
        content: str,
        source_url: Optional[str] = None,
        domain: str | list[str] = "news",
        custom_scores: Optional[dict] = None,
        importance: int = 4,
        valence: float = 0.5,
        arousal: float = 0.4,
    ) -> dict[str, Any]:
        """
        Ingest a piece of external content as news/knowledge memory.
        返回统一结构，供 HTTP 端点直接 JSON 序列化。

        - content: 必填，正文（可很长，会自动 chunk）
        - source_url: 可选，原始出处
        - domain: 默认为 "news"（可被调用者覆盖为其他外部域）
        - custom_scores: 可选，部分提供则补默认（见 SCHEMA §2.7）
        - 其余使用新闻专用安全默认（importance 稍低、情绪中性）

        成功: {"bucket_id": "...", "chunk_count": N, "status": "ok", "domain": [...], "source": "..."}
        失败: {"status": "error", "error": "msg"}
        """
        if not content or not str(content).strip():
            return {"status": "error", "error": "content is required and cannot be empty"}

        try:
            # Normalize domain to list
            if isinstance(domain, str):
                dom_list = [domain.strip()] if domain.strip() else ["news"]
            elif isinstance(domain, (list, tuple)):
                dom_list = [str(d).strip() for d in domain if str(d).strip()] or ["news"]
            else:
                dom_list = ["news"]

            source = f"ingest:{source_url.strip()}" if source_url and str(source_url).strip() else "ingest:news"

            # Direct create — reuses Phase 2 long-content -> chunk hierarchy automatically.
            # BucketManager._ensure_custom_scores_defaults is called inside for non-child chunks.
            base_tags = ["news", "external", "pending_review"] if "news" in [d.lower() for d in dom_list] else ["external", "pending_review"]
            bucket_id = await self.bucket_mgr.create(
                content=str(content),
                tags=base_tags,
                importance=max(1, min(10, int(importance))),
                domain=dom_list,
                valence=max(0.0, min(1.0, float(valence))),
                arousal=max(0.0, min(1.0, float(arousal))),
                bucket_type="dynamic",
                name=None,  # BM will use id or let dehydrator suggest later if needed
                pinned=False,
                protected=False,
                custom_scores=custom_scores,  # may be partial or None → defaults applied
                source=source,
            )

            # Ensure embedding exists for the returned id (the parent/main chunk).
            # - For short content: create did not embed → we do it here with original text.
            # - For long/chunked: _create_long_as_chunks already embedded each part (incl. chunk0=parent);
            #   we re-fetch the *actual stored content* for this id (the semantic part) and (re)embed.
            #   This keeps vectors consistent with what is written in the .md file.
            if self.embedding_engine and getattr(self.embedding_engine, "enabled", False):
                try:
                    stored = await self.bucket_mgr.get(bucket_id)
                    text_for_emb = stored["content"] if stored and stored.get("content") else str(content)
                    await self.embedding_engine.generate_and_store(bucket_id, text_for_emb)
                except Exception as emb_e:
                    logger.warning(f"ingest: embedding generation failed for {bucket_id} (non-fatal): {emb_e}")

            # Read back metadata for accurate chunk_count and confirmation
            try:
                stored = await self.bucket_mgr.get(bucket_id)
                meta = stored.get("metadata", {}) if stored else {}
                chunk_count = int(meta.get("chunk_count", 1))
            except Exception:
                chunk_count = 1

            logger.info(
                f"Ingest successful: {bucket_id} (domain={dom_list}, chunks={chunk_count}, source={source})"
            )

            return {
                "bucket_id": bucket_id,
                "chunk_count": chunk_count,
                "status": "ok",
                "domain": dom_list,
                "source": source,
            }

        except Exception as e:
            logger.warning(f"ingest failed (silently reported to caller): {e}")
            return {"status": "error", "error": str(e)[:500]}
