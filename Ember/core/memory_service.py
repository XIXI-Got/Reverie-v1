# ============================================================
# Module: Memory Service (memory_service.py)
# Shared memory tool implementations for web chat (mirrors MCP semantics).
# hold_with_merge() unifies merge-at-write vs create+dedup across MCP and REST.
# ============================================================

from __future__ import annotations

import json
import logging
import random

from tool_formatters import (
    format_breath_chat_text,
    format_grow_chat_text,
    format_hold_chat_text,
    format_trace_chat_text,
)
from utils import (
    MemoryImmutableError,
    augment_query_with_context,
    count_tokens_approx,
    is_news_domain,
    normalize_project_id,
    strip_wikilinks,
    within_max_idle_days,
)
from spreading_activation import activate as sa_activate, _sa_cfg
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from bucket_manager import BucketManager
    from decay_engine import DecayEngine
    from dedup_engine import DedupEngine
    from dehydrator import Dehydrator
    from embedding_engine import EmbeddingEngine
    from subjective_time import SubjectiveTimeEngine
    from llm_rerank import LLMReranker
    from query_expansion import QueryExpander

logger = logging.getLogger("ember.memory_service")

CHAT_TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "breath",
            "description": (
                "仅在对话明确需要回忆过往时才调用。"
                "有具体话题关键词时传 query 检索；不要随意无 query 全量浮现。"
                "返回记忆摘要与 bucket_id。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索关键词，空则自动浮现"},
                    "top_k": {"type": "integer", "description": "最多返回条数，默认 6"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "hold",
            "description": (
                "记住一条值得保留的信息，写成记忆卡片。"
                "闲聊、重复、短期请求不必存。"
                "pinned=true 钉住（衰减时保持高分）。"
                "长文本会自动拆成多张卡片。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "要记住的内容"},
                    "importance": {"type": "integer", "description": "重要度 1-10，影响衰减强度，默认 5"},
                    "pinned": {"type": "boolean", "description": "是否钉住，默认 false"},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "trace",
            "description": (
                "修改或删除记忆。resolved=1 沉底，pinned=1 钉选。"
                "delete=true 仅用于高度重复、错误或用户明确要求删除。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "bucket_id": {"type": "string"},
                    "content": {"type": "string", "description": "替换正文"},
                    "resolved": {"type": "integer", "description": "1 沉底，0 重新激活"},
                    "pinned": {"type": "integer", "description": "1 钉选，0 取消"},
                    "ref": {"type": "string", "description": "可引用标识，如 love-letter（对话中用 ref:love-letter 触发）"},
                    "importance": {"type": "integer", "description": "1-10"},
                    "delete": {"type": "boolean"},
                },
                "required": ["bucket_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grow",
            "description": "整理较长内容为一条或多条记忆卡片。短内容用 hold 即可；长文本 hold 也会自动拆卡。",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "待整理的长文本"},
                },
                "required": ["content"],
            },
        },
    },
]


class MemoryService:
    """Execute memory tools for ChatEngine (local, no MCP wire protocol)."""

    def __init__(
        self,
        config: dict,
        bucket_mgr: "BucketManager",
        dehydrator: "Dehydrator",
        embedding_engine: "EmbeddingEngine",
        decay_engine: "DecayEngine",
        subjective_time: "SubjectiveTimeEngine",
        dedup_engine: "DedupEngine | None" = None,
        query_expander: "QueryExpander | None" = None,
        llm_reranker: "LLMReranker | None" = None,
        topic_mixer: Any = None,
        card_store: Any = None,
        ember_embedding: Any = None,
        sleep_engine: Any = None,
    ):
        self.config = config
        self.bucket_mgr = bucket_mgr
        self.dehydrator = dehydrator
        self.embedding_engine = embedding_engine
        self.decay_engine = decay_engine
        self.subjective_time = subjective_time
        self.dedup_engine = dedup_engine
        self.query_expander = query_expander
        self.llm_reranker = llm_reranker
        self.topic_mixer = topic_mixer
        self.card_store = card_store
        self.ember_embedding = ember_embedding
        self.sleep_engine = sleep_engine

    def _merge_at_write_enabled(self) -> bool:
        mem = self.config.get("memory", {}) or {}
        return bool(mem.get("merge_at_write", True))

    async def hold_with_merge(
        self,
        content: str,
        tags: list,
        importance: int,
        domain: list,
        valence: float,
        arousal: float,
        name: str = "",
        bucket_type: str | None = None,
        project_id: str = "",
    ) -> tuple[str, bool]:
        """
        Merge into a similar bucket or create a new one.
        When memory.merge_at_write is false, always create and schedule dedup.
        Returns (bucket_id_or_name, is_merged).
        """
        from dedup_engine import _extract_missing_keywords
        from name_writeback import write_back_name_if_needed

        norm_pid = normalize_project_id(project_id)

        if self._merge_at_write_enabled():
            try:
                existing = await self.bucket_mgr.search(
                    content,
                    limit=5,
                    domain_filter=domain or None,
                    project_id=norm_pid,
                )
            except Exception as e:
                logger.warning(f"Search for merge failed, creating new: {e}")
                existing = []

            merge_threshold = self.config.get("merge_threshold", 75)
            if existing and existing[0].get("score", 0) > merge_threshold:
                bucket = existing[0]
                meta = bucket["metadata"]
                if not (
                    meta.get("pinned")
                    or meta.get("protected")
                    or meta.get("immutable")
                ):
                    try:
                        merged = await self.dehydrator.merge(bucket["content"], content)
                        embed_text = bucket["metadata"].get("embedding_text") or ""
                        if embed_text:
                            missing = _extract_missing_keywords(merged, embed_text)
                            if missing:
                                merged = merged.rstrip() + (
                                    "\n【补充关键词：" + "、".join(missing) + "】"
                                )
                        old_v = bucket["metadata"].get("valence", 0.5)
                        old_a = bucket["metadata"].get("arousal", 0.3)
                        merged_valence = round((old_v + valence) / 2, 2)
                        merged_arousal = round((old_a + arousal) / 2, 2)
                        await self.bucket_mgr.update(
                            bucket["id"],
                            content=merged,
                            tags=list(set(bucket["metadata"].get("tags", []) + tags)),
                            importance=max(bucket["metadata"].get("importance", 5), importance),
                            domain=list(set(bucket["metadata"].get("domain", []) + domain)),
                            valence=merged_valence,
                            arousal=merged_arousal,
                        )
                        try:
                            bucket_obj = await self.bucket_mgr.get(bucket["id"])
                            embed_text = (
                                (bucket_obj.get("metadata") or {}).get("embedding_text")
                                if bucket_obj else None
                            )
                            await self.embedding_engine.generate_and_store(
                                bucket["id"], embed_text or merged,
                            )
                        except Exception:
                            pass
                        try:
                            if bucket_obj:
                                await write_back_name_if_needed(
                                    bucket["id"], bucket_obj, self.bucket_mgr,
                                )
                        except Exception:
                            pass
                        return bucket["metadata"].get("name", bucket["id"]), True
                    except MemoryImmutableError:
                        pass
                    except Exception as e:
                        logger.warning(f"Merge failed, creating new: {e}")

        create_kwargs: dict = {
            "content": content,
            "tags": tags,
            "importance": importance,
            "domain": domain,
            "valence": valence,
            "arousal": arousal,
            "name": name or None,
            "mode": self.subjective_time.mode,
            "created_tick": self.subjective_time.current_tick_for_memory(),
            "project_id": norm_pid,
        }
        if bucket_type:
            create_kwargs["bucket_type"] = bucket_type

        bucket_id = await self.bucket_mgr.create(**create_kwargs)
        self.subjective_time.advance(1)

        bucket_obj = None
        try:
            bucket_obj = await self.bucket_mgr.get(bucket_id)
            embed_text = (
                (bucket_obj.get("metadata") or {}).get("embedding_text")
                if bucket_obj else None
            )
            await self.embedding_engine.generate_and_store(bucket_id, embed_text or content)
        except Exception:
            pass

        try:
            if bucket_obj:
                await write_back_name_if_needed(bucket_id, bucket_obj, self.bucket_mgr)
        except Exception:
            pass

        if not self._merge_at_write_enabled() and self.dedup_engine:
            self.dedup_engine.schedule_after_write(bucket_id)

        return bucket_id, False

    async def execute_tool(self, name: str, args: dict[str, Any]) -> str:
        await self.decay_engine.ensure_started()
        handlers = {
            "breath": self._breath,
            "hold": self._hold,
            "trace": self._trace,
            "grow": self._grow,
        }
        fn = handlers.get(name)
        if not fn:
            return f"未知工具: {name}"
        try:
            return await fn(args or {})
        except Exception as e:
            logger.exception(f"tool {name} failed")
            return f"工具执行失败: {e}"

    @staticmethod
    def _filter_hits_for_project(
        hits: list,
        *,
        project_id: str = "",
        isolate_projects: bool = False,
    ) -> list:
        if not isolate_projects and not project_id:
            return hits
        out = []
        for h in hits:
            pid = normalize_project_id(
                (h.get("metadata") or {}).get("project_id") or h.get("project_id")
            )
            if project_id:
                if pid == project_id:
                    out.append(h)
            elif isolate_projects and not pid:
                out.append(h)
        return out

    async def _breath(self, args: dict) -> str:
        query = (args.get("query") or "").strip()
        top_k = max(1, min(int(args.get("top_k") or 6), 12))
        project_id = normalize_project_id(args.get("project_id"))
        isolate = bool(args.get("_isolate_projects"))
        self.subjective_time.advance(1)
        data = await self.breath_data(
            query,
            for_chat=True,
            top_k=top_k,
            project_id=project_id,
            isolate_projects=isolate,
        )
        return format_breath_chat_text(data)

    async def breath_data(
        self,
        query: str = "",
        *,
        max_tokens: int = 10000,
        domain: str = "",
        valence: float = -1,
        arousal: float = -1,
        max_results: int = 20,
        importance_min: int = -1,
        include_adjacent_chunks: bool = False,
        context_suffix: list[str] | None = None,
        use_context: bool = True,
        for_chat: bool = False,
        top_k: int = 6,
        project_id: str = "",
        isolate_projects: bool = False,
    ) -> dict:
        """Structured breath result for MCP formatters or chat (for_chat=True)."""
        max_results = min(max_results, 50)
        max_tokens = min(max_tokens, 20000)
        norm_pid = normalize_project_id(project_id)

        if for_chat:
            return await self._breath_chat_data(
                query, top_k=top_k, project_id=norm_pid,
                isolate_projects=isolate_projects,
            )

        if self.card_store is not None:
            return await self._emerge_card_data(
                query,
                max_tokens=max_tokens,
                max_results=max_results,
                importance_min=importance_min,
                project_id=norm_pid,
            )

        if importance_min >= 1:
            return await self._breath_importance(
                importance_min, max_tokens, project_id=norm_pid,
            )

        if not query or not query.strip():
            if norm_pid:
                return await self._breath_project_replay(
                    norm_pid, max_tokens, max_results,
                )
            return await self._breath_surfacing(max_tokens, max_results)

        if domain.strip().lower() == "feel":
            return await self._breath_feel(max_tokens)

        return await self._breath_query(
            query,
            max_tokens=max_tokens,
            domain=domain,
            valence=valence,
            arousal=arousal,
            max_results=max_results,
            include_adjacent_chunks=include_adjacent_chunks,
            context_suffix=context_suffix,
            use_context=use_context,
            project_id=norm_pid,
        )

    def _format_card_emerge_line(self, card: dict) -> str:
        cid = str(card.get("id") or "")
        title = str(card.get("title") or "").strip() or cid
        summary = str(card.get("summary") or card.get("excerpt") or "").strip().replace("\n", " ")
        if len(summary) > 360:
            summary = summary[:360] + "…"
        score = float(card.get("score") or card.get("importance") or 0)
        cat = str(card.get("category") or "未分类")
        pin = "📌 " if card.get("pinned") or float(card.get("importance") or 0) >= 0.8 else ""
        body = f"{title}：{summary}" if summary else title
        return f"{pin}[权重:{score:.2f}] [card_id:{cid}] [{cat}] {body}"

    async def _emerge_card_data(
        self,
        query: str,
        *,
        max_tokens: int,
        max_results: int,
        importance_min: int = -1,
        project_id: str = "",
    ) -> dict:
        """MCP emerge: read CardStore (not old .md buckets)."""
        from card_surfacing import CardSurfacing
        from memory_scope import item_project_id, normalize_project_id as _np

        cards: list[dict] = []
        q = (query or "").strip()
        if q:
            try:
                ranked = CardSurfacing(self.config).matching_cards(q, limit=max(max_results, 8))
                cards = [c for _, c in ranked]
            except Exception as e:
                logger.warning("emerge card match failed: %s", e)
                cards = []
        else:
            cards = list(self.card_store.list_all())
            cards.sort(
                key=lambda c: float(c.get("score") or c.get("importance") or 0),
                reverse=True,
            )

        if project_id:
            pid = _np(project_id)
            cards = [c for c in cards if item_project_id(c) == pid]

        if importance_min >= 1:
            thresh = importance_min / 10.0
            cards = [c for c in cards if float(c.get("importance") or 0) >= thresh]

        pinned_lines: list[str] = []
        dynamic_lines: list[str] = []
        token_budget = max_tokens
        for card in cards:
            if len(pinned_lines) + len(dynamic_lines) >= max_results:
                break
            line = self._format_card_emerge_line(card)
            n = count_tokens_approx(line)
            if n > token_budget:
                break
            token_budget -= n
            is_pin = bool(card.get("pinned")) or float(card.get("importance") or 0) >= 0.8
            if is_pin and not q:
                pinned_lines.append(line)
            else:
                dynamic_lines.append(line)

        lines = pinned_lines + dynamic_lines
        empty = "没有匹配的记忆卡片。" if q else "卡片池平静，没有需要浮现的记忆。"
        if importance_min >= 1:
            return {
                "mode": "importance_min",
                "lines": lines,
                "empty_message": f"没有重要度 >= {importance_min} 的卡片。",
            }
        if q:
            return {
                "mode": "query",
                "lines": lines,
                "empty_message": empty,
            }
        return {
            "mode": "surfacing",
            "pinned_lines": pinned_lines,
            "dynamic_lines": dynamic_lines,
            "empty_message": empty,
        }

    async def _breath_chat_data(
        self, query: str, *, top_k: int, project_id: str = "",
        isolate_projects: bool = False,
    ) -> dict:
        surf = self.config.get("surfacing", {}) or {}
        min_score = float(
            surf.get("min_retrieval_score") or surf.get("min_cosine", 0.8)
        )
        max_idle = float(surf.get("max_idle_days", 14))

        if query:
            hits = await self.bucket_mgr.search_for_surfacing(
                query,
                limit=max(top_k, 8),
                config=self.config,
            )
            hits = self._filter_hits_for_project(
                hits, project_id=project_id, isolate_projects=isolate_projects,
            )
            lines = []
            for h in hits:
                if float(h.get("retrieval_score") or 0.0) < min_score:
                    continue
                meta = h.get("metadata", {})
                bid = h.get("id", "")
                name = meta.get("name") or bid
                body = (h.get("content") or "")[:280]
                try:
                    await self.bucket_mgr.touch(
                        bid, self.subjective_time.current_tick_for_memory()
                    )
                except Exception:
                    pass
                lines.append(f"[bucket_id:{bid}] {name}: {body}")
                if len(lines) >= top_k:
                    break
            return {
                "mode": "chat_query",
                "lines": lines,
                "empty_message": "未找到与当前话题足够相关的记忆。",
            }

        if project_id:
            entries = self.bucket_mgr._collect_list_entries_by_project(
                project_id, include_archive=False
            )
            entries = self.bucket_mgr._hydrate_buckets_content(entries)
            scored = sorted(
                entries,
                key=lambda b: self.decay_engine.calculate_score(b.get("metadata", {})),
                reverse=True,
            )[:top_k]
            lines = []
            for b in scored:
                m = b.get("metadata", {})
                lines.append(
                    f"[bucket_id:{b['id']}] {m.get('name', b['id'])}: "
                    f"{(b.get('content') or '')[:200]}"
                )
            return {
                "mode": "chat_project_replay",
                "lines": lines,
                "empty_message": f"项目「{project_id}」暂无记忆。",
            }

        all_b = await self.bucket_mgr.list_all(include_archive=False)
        unresolved = [
            b for b in all_b
            if not b.get("metadata", {}).get("resolved")
            and b.get("metadata", {}).get("type") not in ("permanent", "feel")
            and not b.get("metadata", {}).get("pinned")
            and not b.get("metadata", {}).get("protected")
            and within_max_idle_days(b.get("metadata", {}), max_idle)
        ]
        unresolved = self._filter_hits_for_project(
            unresolved, project_id=project_id, isolate_projects=isolate_projects,
        )
        scored = sorted(
            unresolved,
            key=lambda b: self.decay_engine.calculate_score(b.get("metadata", {})),
            reverse=True,
        )[:top_k]

        pinned = [
            b for b in all_b
            if b.get("metadata", {}).get("pinned") or b.get("metadata", {}).get("protected")
        ]

        lines = []
        for b in pinned[:3]:
            m = b.get("metadata", {})
            lines.append(
                f"📌 [bucket_id:{b['id']}] {m.get('name', b['id'])}: "
                f"{(b.get('content') or '')[:200]}"
            )
        for b in scored:
            m = b.get("metadata", {})
            lines.append(
                f"[bucket_id:{b['id']}] {m.get('name', b['id'])}: "
                f"{(b.get('content') or '')[:200]}"
            )
        return {
            "mode": "chat_surfacing",
            "lines": lines,
            "empty_message": "近期没有需要浮现的记忆。",
        }

    async def _breath_importance(
        self, importance_min: int, max_tokens: int, project_id: str = "",
    ) -> dict:
        try:
            if project_id:
                all_buckets = self.bucket_mgr._collect_list_entries_by_project(
                    project_id, include_archive=False
                )
                all_buckets = self.bucket_mgr._hydrate_buckets_content(all_buckets)
            else:
                all_buckets = await self.bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            return {"mode": "error", "message": f"记忆系统暂时无法访问: {e}"}

        filtered = [
            b for b in all_buckets
            if int(b["metadata"].get("importance", 0)) >= importance_min
            and b["metadata"].get("type") not in ("feel",)
            and not is_news_domain(b["metadata"])
        ]
        filtered.sort(key=lambda b: int(b["metadata"].get("importance", 0)), reverse=True)
        filtered = filtered[:20]
        if not filtered:
            return {
                "mode": "importance_min",
                "lines": [],
                "empty_message": f"没有重要度 >= {importance_min} 的记忆。",
            }

        lines = []
        token_used = 0
        for b in filtered:
            if token_used >= max_tokens:
                break
            try:
                clean_meta = {k: v for k, v in b["metadata"].items() if k != "tags"}
                summary = await self.dehydrator.dehydrate(
                    strip_wikilinks(b["content"]), clean_meta
                )
                t = count_tokens_approx(summary)
                if token_used + t > max_tokens:
                    break
                imp = b["metadata"].get("importance", 0)
                lines.append(f"[importance:{imp}] [bucket_id:{b['id']}] {summary}")
                token_used += t
            except Exception as e:
                logger.warning(f"importance_min dehydrate failed: {e}")

        return {
            "mode": "importance_min",
            "lines": lines,
            "empty_message": "没有可以展示的记忆。",
        }

    async def _breath_project_replay(
        self, project_id: str, max_tokens: int, max_results: int,
    ) -> dict:
        """Empty query + project_id: all project memories sorted by decay score."""
        try:
            entries = self.bucket_mgr._collect_list_entries_by_project(
                project_id, include_archive=False
            )
            entries = self.bucket_mgr._hydrate_buckets_content(entries)
        except Exception as e:
            logger.error(f"Project replay list failed / 项目回放列桶失败: {e}")
            return {"mode": "error", "message": "记忆系统暂时无法访问。"}

        if not entries:
            return {
                "mode": "project_replay",
                "pinned_lines": [],
                "dynamic_lines": [],
                "empty_message": f"项目「{project_id}」暂无记忆。",
            }

        scored = sorted(
            entries,
            key=lambda b: self.decay_engine.calculate_score(b.get("metadata", {})),
            reverse=True,
        )[:max_results]

        dynamic_lines = []
        token_budget = max_tokens
        for b in scored:
            if token_budget <= 0:
                break
            try:
                clean_meta = {k: v for k, v in b["metadata"].items() if k != "tags"}
                summary = await self.dehydrator.dehydrate(
                    strip_wikilinks(b["content"]), clean_meta
                )
                summary_tokens = count_tokens_approx(summary)
                if summary_tokens > token_budget:
                    break
                score = self.decay_engine.calculate_score(b["metadata"])
                dynamic_lines.append(
                    f"[权重:{score:.2f}] [bucket_id:{b['id']}] {summary}"
                )
                token_budget -= summary_tokens
            except Exception as e:
                logger.warning(f"Project replay dehydrate failed: {e}")
                continue

        return {
            "mode": "project_replay",
            "pinned_lines": [],
            "dynamic_lines": dynamic_lines,
            "empty_message": f"项目「{project_id}」暂无记忆。",
        }

    async def _breath_surfacing(self, max_tokens: int, max_results: int) -> dict:
        try:
            all_buckets = await self.bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            logger.error(f"Failed to list buckets for surfacing / 浮现列桶失败: {e}")
            return {"mode": "error", "message": "记忆系统暂时无法访问。"}

        pinned_buckets = [
            b for b in all_buckets
            if b["metadata"].get("pinned") or b["metadata"].get("protected")
        ]
        pinned_lines = []
        for b in pinned_buckets:
            try:
                clean_meta = {k: v for k, v in b["metadata"].items() if k != "tags"}
                summary = await self.dehydrator.dehydrate(
                    strip_wikilinks(b["content"]), clean_meta
                )
                pinned_lines.append(f"📌 [核心准则] [bucket_id:{b['id']}] {summary}")
            except Exception as e:
                logger.warning(f"Failed to dehydrate pinned bucket / 钉选桶脱水失败: {e}")
                continue

        surf_cfg = self.config.get("surfacing", {}) or {}
        max_idle = float(surf_cfg.get("max_idle_days", 14))
        unresolved = [
            b for b in all_buckets
            if not b["metadata"].get("resolved", False)
            and b["metadata"].get("type") not in ("permanent", "feel")
            and not b["metadata"].get("pinned", False)
            and not b["metadata"].get("protected", False)
            and not is_news_domain(b["metadata"])
            and within_max_idle_days(b["metadata"], max_idle)
        ]

        logger.info(
            f"Breath surfacing: {len(all_buckets)} total, "
            f"{len(pinned_buckets)} pinned, {len(unresolved)} unresolved"
        )

        scored = sorted(
            unresolved,
            key=lambda b: self.decay_engine.calculate_score(b["metadata"]),
            reverse=True,
        )

        if scored:
            top_scores = [
                (b["metadata"].get("name", b["id"]), self.decay_engine.calculate_score(b["metadata"]))
                for b in scored[:5]
            ]
            logger.info(f"Top unresolved scores: {top_scores}")

        cold_start = [
            b for b in unresolved
            if int(b["metadata"].get("activation_count", 0)) == 0
            and int(b["metadata"].get("importance", 0)) >= 8
        ][:2]
        cold_start_ids = {b["id"] for b in cold_start}
        scored_deduped = [b for b in scored if b["id"] not in cold_start_ids]
        scored_with_cold = cold_start + scored_deduped

        token_budget = max_tokens
        for line in pinned_lines:
            token_budget -= count_tokens_approx(line)

        candidates = list(scored_with_cold)
        if len(candidates) > 1:
            n_cold = len(cold_start)
            non_cold = candidates[n_cold:]
            if len(non_cold) > 1:
                top1 = [non_cold[0]]
                pool = non_cold[1:min(20, len(non_cold))]
                random.shuffle(pool)
                non_cold = top1 + pool + non_cold[min(20, len(non_cold)):]
            candidates = cold_start + non_cold
        candidates = candidates[:max_results]

        dynamic_lines = []
        for b in candidates:
            if token_budget <= 0:
                break
            try:
                clean_meta = {k: v for k, v in b["metadata"].items() if k != "tags"}
                summary = await self.dehydrator.dehydrate(
                    strip_wikilinks(b["content"]), clean_meta
                )
                summary_tokens = count_tokens_approx(summary)
                if summary_tokens > token_budget:
                    break
                score = self.decay_engine.calculate_score(b["metadata"])
                dynamic_lines.append(f"[权重:{score:.2f}] [bucket_id:{b['id']}] {summary}")
                token_budget -= summary_tokens
            except Exception as e:
                logger.warning(f"Failed to dehydrate surfaced bucket / 浮现脱水失败: {e}")
                continue

        return {
            "mode": "surfacing",
            "pinned_lines": pinned_lines,
            "dynamic_lines": dynamic_lines,
            "empty_message": "权重池平静，没有需要处理的记忆。",
        }

    async def _breath_feel(self, max_tokens: int) -> dict:
        try:
            all_buckets = await self.bucket_mgr.list_all(include_archive=False)
            feels = [b for b in all_buckets if b["metadata"].get("type") == "feel"]
            feels.sort(key=lambda b: b["metadata"].get("created", ""), reverse=True)
            if not feels:
                return {"mode": "feel", "entries": [], "empty_message": "没有留下过 feel。"}
            entries = []
            for f in feels:
                created = f["metadata"].get("created", "")
                entry = f"[{created}] [bucket_id:{f['id']}]\n{strip_wikilinks(f['content'])}"
                entries.append(entry)
                if count_tokens_approx("\n---\n".join(entries)) > max_tokens:
                    break
            return {"mode": "feel", "entries": entries}
        except Exception as e:
            logger.error(f"Feel retrieval failed: {e}")
            return {"mode": "feel", "entries": [], "error_message": "读取 feel 失败。"}

    async def _breath_query(
        self,
        query: str,
        *,
        max_tokens: int,
        domain: str,
        valence: float,
        arousal: float,
        max_results: int,
        include_adjacent_chunks: bool,
        context_suffix: list[str] | None,
        use_context: bool,
        project_id: str = "",
    ) -> dict:
        domain_filter = [d.strip() for d in domain.split(",") if d.strip()] or None
        q_valence = valence if 0 <= valence <= 1 else None
        q_arousal = arousal if 0 <= arousal <= 1 else None

        retrieval_cfg = self.config.get("retrieval", {}) or {}
        bm25_w = float(retrieval_cfg.get("bm25_weight", 0.3))
        rec_g = float(retrieval_cfg.get("recency_gamma", 0.1))
        ctx_w = float(retrieval_cfg.get("context_weight", 0.3))
        ctx_default = bool(retrieval_cfg.get("use_context_by_default", True))
        effective_use_ctx = bool(use_context) and ctx_default

        retrieval_query = query
        if effective_use_ctx and context_suffix:
            try:
                retrieval_query = augment_query_with_context(
                    query, context_suffix, n=3, context_weight=ctx_w
                ) or query
            except Exception:
                retrieval_query = query

        expanded_queries: list[str] = []
        if self.query_expander and self.query_expander.enabled:
            try:
                expanded_queries = await self.query_expander.expand(query)
                if expanded_queries:
                    logger.info(f"Query expanded: {query!r} → {expanded_queries}")
            except Exception as e:
                logger.warning(f"Query expansion failed (silent): {e}")

        try:
            surf_mode = str(
                (self.config.get("surfacing", {}) or {}).get("retrieval_mode", "vector_primary")
            )
            if surf_mode == "vector_primary":
                matches = await self.bucket_mgr.search_for_surfacing(
                    retrieval_query,
                    limit=max(max_results, 20),
                    domain_filter=domain_filter,
                    config=self.config,
                    project_id=project_id,
                )
            else:
                matches = await self.bucket_mgr.hybrid_search(
                    retrieval_query,
                    limit=max(max_results, 20),
                    domain_filter=domain_filter,
                    query_valence=q_valence,
                    query_arousal=q_arousal,
                    alpha=bm25_w,
                    gamma=rec_g,
                    project_id=project_id,
                )
        except Exception as e:
            logger.error(f"Surfacing search failed / 检索失败: {e}")
            return {"mode": "error", "message": "检索过程出错，请稍后重试。"}

        if expanded_queries:
            by_id: dict[str, dict] = {b["id"]: b for b in matches}
            for eq in expanded_queries:
                try:
                    eq_ctx = eq
                    if effective_use_ctx and context_suffix:
                        eq_ctx = augment_query_with_context(
                            eq, context_suffix, n=3, context_weight=ctx_w
                        ) or eq
                    if surf_mode == "vector_primary":
                        eq_matches = await self.bucket_mgr.search_for_surfacing(
                            eq_ctx, limit=max(max_results, 20),
                            domain_filter=domain_filter, config=self.config,
                            project_id=project_id,
                        )
                    else:
                        eq_matches = await self.bucket_mgr.hybrid_search(
                            eq_ctx, limit=max(max_results, 20),
                            domain_filter=domain_filter,
                            query_valence=q_valence, query_arousal=q_arousal,
                            alpha=bm25_w, gamma=rec_g,
                            project_id=project_id,
                        )
                    for b in eq_matches:
                        bid = b.get("id", "")
                        if bid in by_id:
                            existing = by_id[bid]
                            if float(b.get("retrieval_score", 0)) > float(
                                existing.get("retrieval_score", 0)
                            ):
                                by_id[bid] = b
                        else:
                            by_id[bid] = b
                except Exception as e:
                    logger.warning(f"Expanded query search failed for {eq!r}: {e}")
            matches = list(by_id.values())
            matches.sort(
                key=lambda b: float(b.get("retrieval_score", 0) or 0), reverse=True
            )

        surf_cfg = self.config.get("surfacing", {}) or {}
        min_rscore = float(
            surf_cfg.get("min_retrieval_score") or surf_cfg.get("min_cosine", 0.8)
        )
        matches = [
            b for b in matches
            if not (b.get("metadata", {}).get("pinned") or b.get("metadata", {}).get("protected"))
            and float(b.get("retrieval_score") or 0.0) >= min_rscore
        ]

        sa_cfg = _sa_cfg(self.config)
        if bool(sa_cfg.get("enabled", False)) and matches:
            n_seeds = int(sa_cfg.get("seed_count", 5))
            seed_ids = [
                str(b["id"])
                for b in sorted(
                    matches,
                    key=lambda x: float(x.get("retrieval_score") or 0),
                    reverse=True,
                )[:n_seeds]
            ]
            try:
                activation_map = await sa_activate(
                    seed_ids, self.config, self.bucket_mgr, self.embedding_engine,
                )
                for b in matches:
                    act_info = activation_map.get(b["id"])
                    base = float(b.get("retrieval_score") or 0)
                    if act_info:
                        b["activation"] = act_info["activation"]
                        b["activation_hops"] = act_info.get("hops", 0)
                        b["activation_source"] = act_info.get("source_paths", [])
                        b["is_seed"] = act_info.get("is_seed", False)
                        b["_merged_score"] = base * (
                            1 + act_info["activation"] * float(sa_cfg.get("activation_weight", 0.3))
                        )
                    else:
                        b["activation"] = 0.0
                        b["activation_hops"] = 0
                        b["activation_source"] = []
                        b["is_seed"] = False
                        b["_merged_score"] = base
                matches.sort(
                    key=lambda b: float(b.get("_merged_score") or 0), reverse=True
                )
            except Exception as e:
                logger.warning(f"Spreading activation failed (fallback to score-sort): {e}")

        if self.llm_reranker and self.llm_reranker.enabled and matches and query.strip():
            try:
                reranked = await self.llm_reranker.rerank(query, matches)
                if reranked:
                    matches = reranked
                    logger.info(
                        f"LLM rerank applied: {len(matches)} items re-ranked for {query!r}"
                    )
            except Exception as e:
                logger.warning(f"LLM rerank failed (silent): {e}")

        lines = []
        token_used = 0
        adjacent_added: set[str] = set()
        chunk_window = int(self.config.get("chunk", {}).get("adjacent_window", 1))
        for bucket in matches:
            if token_used >= max_tokens:
                break
            try:
                clean_meta = {k: v for k, v in bucket["metadata"].items() if k != "tags"}
                if q_valence is not None and "valence" in clean_meta:
                    original_v = float(clean_meta.get("valence", 0.5))
                    shift = (q_valence - 0.5) * 0.2
                    clean_meta["valence"] = max(0.0, min(1.0, original_v + shift))
                summary = await self.dehydrator.dehydrate(
                    strip_wikilinks(bucket["content"]), clean_meta
                )
                summary_tokens = count_tokens_approx(summary)
                if token_used + summary_tokens > max_tokens:
                    break
                await self.bucket_mgr.touch(bucket["id"])
                self.decay_engine.record_engagement(
                    bucket["id"], bucket.get("metadata", {})
                )

                m = bucket["metadata"]
                chunk_prefix = ""
                if m.get("type") == "chunk" and m.get("parent_id"):
                    pid = m.get("parent_id")
                    ci = m.get("chunk_index", "?")
                    cc = m.get("chunk_count", "?")
                    chunk_prefix = f"[chunk:{pid}#{ci}/{cc}] "

                if bucket.get("vector_match"):
                    summary = f"[语义关联] {chunk_prefix}[bucket_id:{bucket['id']}] {summary}"
                else:
                    summary = f"{chunk_prefix}[bucket_id:{bucket['id']}] {summary}"

                activation_hops = int(bucket.get("activation_hops") or 0)
                activation_sources = bucket.get("activation_source") or []
                if activation_hops > 0 and activation_sources:
                    src_display = ",".join(activation_sources[:3])
                    summary = f"[↗{src_display}_{activation_hops}hop] {summary}"
                elif bool(bucket.get("is_seed")):
                    summary = f"[⊙seed] {summary}"

                lines.append(summary)
                token_used += summary_tokens

                if include_adjacent_chunks and m.get("type") == "chunk" and m.get("parent_id"):
                    pid = m["parent_id"]
                    try:
                        ci = int(m.get("chunk_index", 0))
                        adjs = await self.bucket_mgr.get_adjacent_chunks(
                            pid, ci, chunk_window
                        )
                        for adj in adjs:
                            aid = adj["id"]
                            if aid in adjacent_added:
                                continue
                            adjacent_added.add(aid)
                            a_clean = {
                                k: v for k, v in adj["metadata"].items() if k != "tags"
                            }
                            a_sum = await self.dehydrator.dehydrate(
                                strip_wikilinks(adj["content"]), a_clean
                            )
                            a_m = adj["metadata"]
                            a_pid = a_m.get("parent_id", pid)
                            a_ci = a_m.get("chunk_index", "?")
                            a_cc = a_m.get("chunk_count", "?")
                            a_sum = (
                                f"[adjacent_chunk:{a_pid}#{a_ci}/{a_cc}] "
                                f"[bucket_id:{aid}] {a_sum}"
                            )
                            a_tok = count_tokens_approx(a_sum)
                            if token_used + a_tok > max_tokens:
                                break
                            lines.append(a_sum)
                            token_used += a_tok
                            try:
                                await self.bucket_mgr.touch(aid)
                                self.decay_engine.record_engagement(
                                    aid, adj.get("metadata", {})
                                )
                            except Exception:
                                pass
                    except Exception as e:
                        logger.warning(f"adjacent chunk fetch failed for {pid}: {e}")
            except Exception as e:
                logger.warning(f"Failed to dehydrate search result / 检索结果脱水失败: {e}")
                continue

        if len(matches) < 3 and random.random() < 0.4 and not project_id:
            try:
                all_buckets = await self.bucket_mgr.list_all(include_archive=False)
                matched_ids = {b["id"] for b in matches}
                low_weight = [
                    b for b in all_buckets
                    if b["id"] not in matched_ids
                    and self.decay_engine.calculate_score(b["metadata"]) < 2.0
                ]
                if low_weight:
                    drifted = random.sample(
                        low_weight, min(random.randint(1, 3), len(low_weight))
                    )
                    drift_results = []
                    for b in drifted:
                        clean_meta = {
                            k: v for k, v in b["metadata"].items() if k != "tags"
                        }
                        summary = await self.dehydrator.dehydrate(
                            strip_wikilinks(b["content"]), clean_meta
                        )
                        drift_results.append(f"[surface_type: random]\n{summary}")
                    lines.append(
                        "--- 忽然想起来 ---\n" + "\n---\n".join(drift_results)
                    )
            except Exception as e:
                logger.warning(f"Random surfacing failed / 随机浮现失败: {e}")

        webhook = None
        if not lines:
            webhook = {"mode": "empty", "matches": 0}
        else:
            final_preview = "\n---\n".join(lines)
            webhook = {
                "mode": "ok",
                "matches": len(matches),
                "chars": len(final_preview),
            }

        return {
            "mode": "query",
            "lines": lines,
            "empty_message": "未找到相关记忆。",
            "match_count": len(matches),
            "webhook": webhook,
        }

    def _domain_to_category(self, domain: list | None) -> str:
        from card_store import normalize_category

        for raw in domain or []:
            cat = normalize_category(str(raw))
            if cat != "未分类":
                return cat
        return "未分类"

    async def _index_card_labels(self, card_id: str, labels: list[str]) -> None:
        if not labels:
            return
        try:
            from card_store import LabelIndexStore

            store = LabelIndexStore(self.config)
            for label in labels:
                name = str(label).strip()
                if not name:
                    continue
                existing = store.get(name) or {}
                ids = list(existing.get("card_ids") or [])
                if card_id not in ids:
                    ids.append(card_id)
                store._write_label(existing.get("name") or name, ids)
        except Exception as e:
            logger.warning("card label index failed for %s: %s", card_id, e)

    async def _embed_card(self, card: dict) -> None:
        if not self.ember_embedding or not getattr(self.ember_embedding, "enabled", False):
            return
        try:
            from reindex import card_embed_text

            cid = str(card.get("id") or "")
            text = card_embed_text(card)
            if cid and text.strip():
                ok = await self.ember_embedding.generate_and_store(cid, "card", text)
                if not ok:
                    logger.warning("card embedding failed for %s", cid)
        except Exception as e:
            logger.warning("card embedding failed: %s", e)

    async def _hold_one_card(
        self,
        content: str,
        *,
        tags: list[str],
        importance: int,
        pinned: bool,
        project_id: str,
        for_chat: bool,
        title: str = "",
        category: str = "",
    ) -> dict:
        import uuid

        from card_store import clean_topic_labels, normalize_category

        analysis: dict = {}
        try:
            analysis = await self.dehydrator.analyze(content)
        except Exception as e:
            logger.warning("hold card analyze failed: %s", e)
            analysis = {}

        title = (title or analysis.get("suggested_name") or "").strip()
        if not title:
            title = next(
                (ln.strip()[:40] for ln in content.splitlines() if ln.strip()),
                "未命名卡片",
            )[:40]
        category = normalize_category(
            category or self._domain_to_category(analysis.get("domain"))
        )
        labels = clean_topic_labels(
            list(dict.fromkeys(list(analysis.get("tags") or []) + list(tags or [])))
        )
        imp = max(0.1, min(1.0, importance / 10.0))
        if pinned:
            imp = max(imp, 0.8)

        cid = "card_" + uuid.uuid4().hex[:12]
        summary = content.strip().split("\n", 1)[0].strip()[:120] or title
        card = {
            "id": cid,
            "title": title,
            "summary": summary,
            "excerpt": content,
            "content": content,
            "category": category,
            "topic_labels": labels,
            "importance": imp,
            "score": imp,
            "pinned": bool(pinned),
            "project_id": project_id or "",
            "source": "hold",
        }
        saved = self.card_store.save(card)
        card["id"] = saved
        await self._index_card_labels(saved, labels)
        await self._embed_card(card)

        payload = {
            "card_id": saved,
            "bucket_id": saved,
            "result_name": saved,
            "title": title,
            "name": title,
            "category": category,
            "domain": [category],
            "label": "记忆",
        }
        if for_chat:
            return {"mode": "chat_memory", **payload}
        return {"mode": "pinned" if pinned else "create", **payload}

    async def _hold_card(
        self,
        content: str,
        *,
        tags: list[str],
        importance: int,
        pinned: bool,
        project_id: str,
        for_chat: bool,
    ) -> dict:
        """Write one or more CardStore cards. Long text is digested first."""
        split_at = 1500
        if len(content) > split_at:
            items: list[dict] = []
            try:
                items = await self.dehydrator.digest(content)
            except Exception as e:
                logger.warning("hold digest failed, storing as one card: %s", e)
                items = []
            pieces = []
            for item in (items or [])[:8]:
                text = (item.get("content") or item.get("summary") or "").strip()
                if text:
                    pieces.append(item)
            if len(pieces) > 1:
                results = []
                for item in pieces:
                    text = (item.get("content") or item.get("summary") or "").strip()
                    imp = item.get("importance", importance)
                    if not isinstance(imp, int):
                        imp = importance
                    results.append(
                        await self._hold_one_card(
                            text,
                            tags=list(tags) + list(item.get("tags") or []),
                            importance=max(1, min(10, imp)),
                            pinned=pinned,
                            project_id=project_id,
                            for_chat=for_chat,
                            title=str(item.get("name") or ""),
                            category=self._domain_to_category(item.get("domain")),
                        )
                    )
                return {
                    "mode": "digest_cards",
                    "results": results,
                    "total": len(results),
                }

        return await self._hold_one_card(
            content,
            tags=tags,
            importance=importance,
            pinned=pinned,
            project_id=project_id,
            for_chat=for_chat,
        )

    async def _hold(self, args: dict) -> str:
        data = await self.hold_data(
            content=(args.get("content") or "").strip(),
            importance=int(args.get("importance") or 5),
            pinned=bool(args.get("pinned", False)),
            project_id=normalize_project_id(args.get("project_id")),
            for_chat=True,
        )
        return format_hold_chat_text(data)

    async def hold_data(
        self,
        content: str,
        *,
        tags: str = "",
        importance: int = 5,
        pinned: bool = False,
        feel: bool = False,
        source_bucket: str = "",
        valence: float = -1,
        arousal: float = -1,
        project_id: str = "",
        for_chat: bool = False,
    ) -> dict:
        """Structured hold result for MCP formatters or chat (for_chat=True)."""
        from name_writeback import write_back_name_if_needed

        if not content or not content.strip():
            msg = "内容过短，未存储。" if for_chat else "内容为空，无法存储。"
            return {"mode": "error", "message": msg}

        content = content.strip()
        if for_chat and len(content) < 4:
            return {"mode": "error", "message": "内容过短，未存储。"}

        importance = max(1, min(10, importance))
        extra_tags = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
        norm_pid = normalize_project_id(project_id)

        if self.card_store is not None:
            return await self._hold_card(
                content,
                tags=extra_tags,
                importance=importance,
                pinned=pinned,
                project_id=norm_pid,
                for_chat=for_chat,
            )

        if for_chat and len(content) > 2000:
            return {"mode": "error", "message": "内容较长，请使用 grow 工具。"}

        if feel:
            feel_valence = valence if 0 <= valence <= 1 else (0.5 if for_chat else 0.5)
            feel_arousal = arousal if 0 <= arousal <= 1 else (0.3 if for_chat else 0.3)
            imp = max(importance, 6) if for_chat else 5
            domain: list = []
            tag_list: list = []
            name = None
            if for_chat:
                try:
                    analysis = await self.dehydrator.analyze(content)
                    domain = analysis.get("domain", ["未分类"])
                    tag_list = analysis.get("tags", [])
                    name = analysis.get("suggested_name") or None
                    feel_valence = float(analysis.get("valence", feel_valence))
                    feel_arousal = float(analysis.get("arousal", feel_arousal))
                except Exception:
                    domain = ["未分类"]
            bucket_id = await self.bucket_mgr.create(
                content=content,
                tags=tag_list,
                importance=imp,
                domain=domain,
                valence=feel_valence,
                arousal=feel_arousal,
                name=name,
                bucket_type="feel",
                mode=self.subjective_time.mode,
                created_tick=self.subjective_time.current_tick_for_memory(),
                project_id=norm_pid,
            )
            self.subjective_time.advance(1)
            bucket_obj = None
            try:
                if self.embedding_engine and self.embedding_engine.enabled:
                    bucket_obj = await self.bucket_mgr.get(bucket_id)
                    embed_text = (
                        (bucket_obj.get("metadata") or {}).get("embedding_text")
                        if bucket_obj else None
                    )
                    await self.embedding_engine.generate_and_store(
                        bucket_id, embed_text or content,
                    )
            except Exception:
                pass
            try:
                if bucket_obj:
                    await write_back_name_if_needed(bucket_id, bucket_obj, self.bucket_mgr)
            except Exception:
                pass
            if source_bucket:
                try:
                    update_kwargs: dict = {"digested": True}
                    if 0 <= valence <= 1:
                        update_kwargs["model_valence"] = feel_valence
                    elif for_chat:
                        update_kwargs["digested"] = True
                    await self.bucket_mgr.update(source_bucket, **update_kwargs)
                except Exception:
                    pass
            if for_chat:
                label = "感受"
                disp = name or bucket_id
                return {
                    "mode": "chat_feel",
                    "bucket_id": bucket_id,
                    "name": disp,
                    "domain": domain,
                    "label": label,
                }
            return {"mode": "feel", "bucket_id": bucket_id}

        try:
            analysis = await self.dehydrator.analyze(content)
        except Exception as e:
            logger.warning(f"Auto-tagging failed, using defaults: {e}")
            analysis = {
                "domain": ["未分类"], "valence": 0.5, "arousal": 0.3,
                "tags": [], "suggested_name": "",
            }

        domain = analysis["domain"]
        final_valence = valence if 0 <= valence <= 1 else analysis["valence"]
        final_arousal = arousal if 0 <= arousal <= 1 else analysis["arousal"]
        all_tags = list(dict.fromkeys(analysis.get("tags", []) + extra_tags))
        suggested_name = analysis.get("suggested_name", "")

        if pinned:
            bucket_id = await self.bucket_mgr.create(
                content=content,
                tags=all_tags,
                importance=10,
                domain=domain,
                valence=final_valence,
                arousal=final_arousal,
                name=suggested_name or None,
                bucket_type="permanent",
                pinned=True,
                mode=self.subjective_time.mode,
                created_tick=self.subjective_time.current_tick_for_memory(),
                project_id=norm_pid,
            )
            self.subjective_time.advance(1)
            bucket_obj = None
            try:
                bucket_obj = await self.bucket_mgr.get(bucket_id)
                embed_text = (
                    (bucket_obj.get("metadata") or {}).get("embedding_text")
                    if bucket_obj else None
                )
                await self.embedding_engine.generate_and_store(bucket_id, embed_text or content)
            except Exception:
                pass
            try:
                if bucket_obj:
                    await write_back_name_if_needed(bucket_id, bucket_obj, self.bucket_mgr)
            except Exception:
                pass
            return {"mode": "pinned", "bucket_id": bucket_id, "domain": domain}

        result_name, is_merged = await self.hold_with_merge(
            content=content,
            tags=all_tags,
            importance=importance,
            domain=domain,
            valence=final_valence,
            arousal=final_arousal,
            name=suggested_name,
            bucket_type="dynamic",
            project_id=norm_pid,
        )
        if for_chat:
            return {
                "mode": "chat_memory",
                "bucket_id": result_name,
                "name": suggested_name or result_name,
                "domain": domain,
                "label": "记忆",
            }
        return {
            "mode": "merge" if is_merged else "create",
            "result_name": result_name,
            "domain": domain,
        }

    async def _trace(self, args: dict) -> str:
        data = await self.trace_data(
            bucket_id=(args.get("bucket_id") or "").strip(),
            content=str(args["content"]) if args.get("content") else "",
            importance=int(args["importance"]) if isinstance(args.get("importance"), int) else -1,
            resolved=int(args["resolved"]) if args.get("resolved") in (0, 1) else -1,
            pinned=int(args["pinned"]) if args.get("pinned") in (0, 1) else -1,
            ref=str(args.get("ref", "")).strip(),
            delete=bool(args.get("delete", False)),
            for_chat=True,
        )
        return format_trace_chat_text(data)

    async def trace_data(
        self,
        bucket_id: str,
        *,
        name: str = "",
        domain: str = "",
        valence: float = -1,
        arousal: float = -1,
        importance: int = -1,
        tags: str = "",
        resolved: int = -1,
        pinned: int = -1,
        digested: int = -1,
        content: str = "",
        ref: str = "",
        delete: bool = False,
        for_chat: bool = False,
    ) -> dict:
        if not bucket_id:
            return {"mode": "error", "message": "请提供 bucket_id。" if for_chat else "请提供有效的 bucket_id。"}

        if delete:
            try:
                ok = await self.bucket_mgr.delete(bucket_id)
            except MemoryImmutableError as e:
                return {"mode": "forbidden", "message": str(e), "bucket_id": bucket_id}
            if ok and self.embedding_engine:
                self.embedding_engine.delete_embedding(bucket_id)
            if for_chat:
                return {
                    "mode": "deleted" if ok else "not_found",
                    "bucket_id": bucket_id,
                }
            return {
                "mode": "deleted" if ok else "not_found",
                "bucket_id": bucket_id,
                "mcp": True,
            }

        bucket = await self.bucket_mgr.get(bucket_id)
        if not bucket:
            return {"mode": "not_found", "bucket_id": bucket_id}

        updates: dict = {}
        if for_chat:
            if content:
                updates["content"] = content
            imp = importance
            if isinstance(imp, int) and 1 <= imp <= 10:
                updates["importance"] = imp
            for k in ("resolved", "pinned"):
                v = {"resolved": resolved, "pinned": pinned}.get(k, -1)
                if v in (0, 1):
                    updates[k] = bool(v)
                    if k == "pinned" and v == 1:
                        updates["importance"] = 10
            if ref:
                updates["ref"] = ref
        else:
            if name:
                updates["name"] = name
            if domain:
                updates["domain"] = [d.strip() for d in domain.split(",") if d.strip()]
            if 0 <= valence <= 1:
                updates["valence"] = valence
            if 0 <= arousal <= 1:
                updates["arousal"] = arousal
            if 1 <= importance <= 10:
                updates["importance"] = importance
            if tags:
                updates["tags"] = [t.strip() for t in tags.split(",") if t.strip()]
            if resolved in (0, 1):
                updates["resolved"] = bool(resolved)
            if pinned in (0, 1):
                updates["pinned"] = bool(pinned)
                if pinned == 1:
                    updates["importance"] = 10
            if digested in (0, 1):
                updates["digested"] = bool(digested)
            if content:
                updates["content"] = content
            if ref and str(ref).strip():
                updates["ref"] = str(ref).strip()

        if not updates:
            msg = "没有需要修改的字段。" if for_chat else "没有任何字段需要修改。"
            return {"mode": "noop", "message": msg}

        try:
            ok = await self.bucket_mgr.update(bucket_id, **updates)
        except MemoryImmutableError as e:
            return {"mode": "forbidden", "message": str(e), "bucket_id": bucket_id}
        if not ok:
            return {"mode": "error", "message": f"修改失败: {bucket_id}"}

        if "content" in updates and self.embedding_engine:
            try:
                await self.embedding_engine.generate_and_store(bucket_id, updates["content"])
            except Exception:
                pass

        if for_chat:
            return {"mode": "updated", "bucket_id": bucket_id, "fields": list(updates.keys())}
        return {"mode": "updated", "bucket_id": bucket_id, "updates": updates}

    async def _grow(self, args: dict) -> str:
        content = (args.get("content") or "").strip()
        data = await self.grow_data(
            content,
            for_chat=True,
            project_id=normalize_project_id(args.get("project_id")),
        )
        return format_grow_chat_text(data)

    async def grow_data(
        self, content: str, *, for_chat: bool = False, project_id: str = "",
    ) -> dict:
        if not content or not content.strip():
            msg = "内容为空。" if for_chat else "内容为空，无法整理。"
            return {"mode": "error", "message": msg}

        content = content.strip()
        if self.card_store is not None:
            return await self.hold_data(
                content, for_chat=for_chat, project_id=project_id,
            )

        short_threshold = 80 if for_chat else 30

        if len(content) < short_threshold:
            if for_chat:
                hold_data = await self.hold_data(
                    content=content, importance=5, for_chat=True,
                    project_id=project_id,
                )
                return {"mode": "chat_short", "hold": hold_data}
            try:
                analysis = await self.dehydrator.analyze(content)
            except Exception as e:
                logger.warning(f"Fast-path analyze failed: {e}")
                analysis = {
                    "domain": ["未分类"], "valence": 0.5, "arousal": 0.3,
                    "tags": [], "suggested_name": "",
                }
            result_name, is_merged = await self.hold_with_merge(
                content=content,
                tags=analysis.get("tags", []),
                importance=(
                    analysis.get("importance", 5)
                    if isinstance(analysis.get("importance"), int) else 5
                ),
                domain=analysis.get("domain", ["未分类"]),
                valence=analysis.get("valence", 0.5),
                arousal=analysis.get("arousal", 0.3),
                name=analysis.get("suggested_name", ""),
            )
            return {
                "mode": "short",
                "merged": is_merged,
                "result_name": result_name,
                "analysis": analysis,
            }

        try:
            items = await self.dehydrator.digest(content)
        except Exception as e:
            logger.warning(f"grow digest failed: {e}" if for_chat else None)
            if for_chat:
                hold_data = await self.hold_data(
                    content=content, importance=6, for_chat=True,
                    project_id=project_id,
                )
                return {"mode": "chat_fallback", "hold": hold_data}
            return {"mode": "error", "message": f"日记整理失败: {e}"}

        if not items:
            if for_chat:
                hold_data = await self.hold_data(
                    content=content, importance=6, for_chat=True,
                    project_id=project_id,
                )
                return {"mode": "chat_fallback", "hold": hold_data}
            return {"mode": "error", "message": "内容为空或整理失败。"}

        results: list[dict] = []
        created = merged = 0
        limit = 6 if for_chat else len(items)

        for item in items[:limit]:
            text = (item.get("content") or item.get("summary") or "").strip()
            if not text and not for_chat:
                text = item.get("content", "").strip()
            if not text:
                continue
            if for_chat:
                hold_data = await self.hold_data(
                    content=text,
                    importance=(
                        int(item.get("importance", 5))
                        if isinstance(item.get("importance"), int) else 5
                    ),
                    for_chat=True,
                    project_id=project_id,
                )
                results.append(hold_data)
            else:
                try:
                    result_name, is_merged = await self.hold_with_merge(
                        content=item["content"],
                        tags=item.get("tags", []),
                        importance=item.get("importance", 5),
                        domain=item.get("domain", ["未分类"]),
                        valence=item.get("valence", 0.5),
                        arousal=item.get("arousal", 0.3),
                        name=item.get("name", ""),
                    )
                    if is_merged:
                        results.append({"kind": "merged", "name": result_name})
                        merged += 1
                    else:
                        results.append({
                            "kind": "created",
                            "name": item.get("name", result_name),
                        })
                        created += 1
                except Exception as e:
                    logger.warning(f"Diary item failed: {item.get('name', '?')}: {e}")
                    results.append({"kind": "failed", "name": item.get("name", "?")})

        if for_chat:
            return {"mode": "chat_digest", "results": results}
        return {
            "mode": "digest",
            "total": len(items),
            "created": created,
            "merged": merged,
            "results": results,
        }

    async def pulse_data(
        self, include_archive: bool = False, *, decay_running: bool = False,
    ) -> dict:
        try:
            stats = await self.bucket_mgr.get_stats()
        except Exception as e:
            return {"mode": "error", "message": f"获取系统状态失败: {e}"}

        status = {
            "permanent_count": stats["permanent_count"],
            "dynamic_count": stats["dynamic_count"],
            "archive_count": stats["archive_count"],
            "total_size_kb": stats["total_size_kb"],
            "decay_running": decay_running,
        }

        try:
            buckets = await self.bucket_mgr.list_all(include_archive=include_archive)
        except Exception as e:
            return {"mode": "partial", "status": status, "list_error": str(e)}

        lines = []
        for b in buckets:
            meta = b.get("metadata", {})
            if meta.get("pinned") or meta.get("protected"):
                icon = "📌"
            elif meta.get("type") == "permanent":
                icon = "📦"
            elif meta.get("type") == "feel":
                icon = "🫧"
            elif meta.get("type") == "archived":
                icon = "🗄️"
            elif meta.get("resolved", False):
                icon = "✅"
            else:
                icon = "💭"
            try:
                score = self.decay_engine.calculate_score(meta)
            except Exception:
                score = 0.0
            lines.append({
                "icon": icon,
                "name": meta.get("name", b["id"]),
                "bucket_id": b["id"],
                "resolved": bool(meta.get("resolved", False)),
                "domains": meta.get("domain", []),
                "valence": meta.get("valence", 0.5),
                "arousal": meta.get("arousal", 0.3),
                "importance": meta.get("importance", "?"),
                "score": score,
                "tags": meta.get("tags", []),
            })

        return {"mode": "ok", "status": status, "lines": lines, "empty": not buckets}

    async def recall_data(self) -> dict:
        await self.decay_engine.ensure_started()
        if self.card_store is not None:
            cards = list(self.card_store.list_all())
            cards.sort(key=lambda c: str(c.get("created") or c.get("updated") or ""), reverse=True)
            recent = cards[:10]
            if not recent:
                return {"mode": "empty", "message": "没有需要消化的新卡片。"}
            parts = []
            for card in recent:
                cid = str(card.get("id") or "")
                title = str(card.get("title") or cid)
                preview = str(card.get("summary") or card.get("excerpt") or "")[:500]
                parts.append({
                    "name": title,
                    "title": title,
                    "card_id": cid,
                    "bucket_id": cid,
                    "category": str(card.get("category") or "未分类"),
                    "created": str(card.get("created") or ""),
                    "content_preview": preview,
                    "pinned": bool(card.get("pinned")),
                    "importance": card.get("importance"),
                    "score": card.get("score"),
                })
            connection_hint = ""
            if self.ember_embedding and getattr(self.ember_embedding, "enabled", False) and len(recent) >= 2:
                try:
                    ids = [str(c.get("id") or "") for c in recent if c.get("id")]
                    names = {str(c.get("id")): str(c.get("title") or c.get("id")) for c in recent}
                    embeddings = {}
                    for cid in ids:
                        emb = await self.ember_embedding.get_embedding(cid)
                        if emb is not None:
                            embeddings[cid] = emb
                    best_pair = None
                    best_sim = 0.0
                    id_list = list(embeddings.keys())
                    for i, id_a in enumerate(id_list):
                        for id_b in id_list[i + 1:]:
                            sim = self.ember_embedding.cosine_similarity(
                                embeddings[id_a], embeddings[id_b],
                            )
                            if sim > best_sim:
                                best_sim = sim
                                best_pair = (id_a, id_b)
                    if best_pair and best_sim > 0.5:
                        connection_hint = (
                            f"\n💭 [{names[best_pair[0]]}] 和 [{names[best_pair[1]]}] "
                            f"似乎有关联 (相似度:{best_sim:.2f})——不替你下结论，你自己想。\n"
                        )
                except Exception as e:
                    logger.warning("recall card connection hint failed: %s", e)
            return {
                "mode": "ok",
                "parts": parts,
                "connection_hint": connection_hint,
                "crystal_hint": "",
                "webhook": {"recent": len(recent)},
            }

        try:
            all_buckets = await self.bucket_mgr.list_all(include_archive=False)
        except Exception as e:
            logger.error(f"recall list buckets failed: {e}")
            return {"mode": "error", "message": "记忆系统暂时无法访问。"}

        candidates = [
            b for b in all_buckets
            if b["metadata"].get("type") not in ("permanent", "feel")
            and not b["metadata"].get("pinned", False)
            and not b["metadata"].get("protected", False)
            and not is_news_domain(b["metadata"])
        ]
        candidates.sort(key=lambda b: b["metadata"].get("created", ""), reverse=True)
        recent = candidates[:10]

        if not recent:
            return {"mode": "empty", "message": "没有需要消化的新记忆。"}

        parts = []
        for b in recent:
            meta = b["metadata"]
            parts.append({
                "name": meta.get("name", b["id"]),
                "bucket_id": b["id"],
                "resolved": bool(meta.get("resolved", False)),
                "domains": meta.get("domain", []),
                "valence": meta.get("valence", 0.5),
                "arousal": meta.get("arousal", 0.3),
                "created": meta.get("created", ""),
                "content_preview": strip_wikilinks(b["content"][:500]),
            })

        connection_hint = ""
        if self.embedding_engine and self.embedding_engine.enabled and len(recent) >= 2:
            try:
                best_pair = None
                best_sim = 0.0
                ids = [b["id"] for b in recent]
                names = {b["id"]: b["metadata"].get("name", b["id"]) for b in recent}
                embeddings = {}
                for bid in ids:
                    emb = await self.embedding_engine.get_embedding(bid)
                    if emb is not None:
                        embeddings[bid] = emb
                for i, id_a in enumerate(ids):
                    for id_b in ids[i + 1:]:
                        if id_a in embeddings and id_b in embeddings:
                            sim = self.embedding_engine._cosine_similarity(
                                embeddings[id_a], embeddings[id_b],
                            )
                            if sim > best_sim:
                                best_sim = sim
                                best_pair = (id_a, id_b)
                if best_pair and best_sim > 0.5:
                    connection_hint = (
                        f"\n💭 [{names[best_pair[0]]}] 和 [{names[best_pair[1]]}] "
                        f"似乎有关联 (相似度:{best_sim:.2f})——不替你下结论，你自己想。\n"
                    )
            except Exception as e:
                logger.warning(f"recall connection hint failed: {e}")

        crystal_hint = ""
        if self.embedding_engine and self.embedding_engine.enabled:
            try:
                feels = [b for b in all_buckets if b["metadata"].get("type") == "feel"]
                if len(feels) >= 3:
                    feel_embeddings = {}
                    for f in feels:
                        emb = await self.embedding_engine.get_embedding(f["id"])
                        if emb is not None:
                            feel_embeddings[f["id"]] = emb
                    for fid, femb in feel_embeddings.items():
                        similar_feels = []
                        for oid, oemb in feel_embeddings.items():
                            if oid != fid:
                                sim = self.embedding_engine._cosine_similarity(femb, oemb)
                                if sim > 0.7:
                                    similar_feels.append(oid)
                        if len(similar_feels) >= 2:
                            feel_bucket = next((f for f in feels if f["id"] == fid), None)
                            if feel_bucket and not feel_bucket["metadata"].get("pinned"):
                                preview = strip_wikilinks(feel_bucket["content"][:80])
                                crystal_hint = (
                                    f"\n🔮 你已经写过 {len(similar_feels)+1} 条相似的 feel "
                                    f"（围绕「{preview}…」）。"
                                    f"如果这已经是确信而不只是感受了，"
                                    f"你可以用 hold(content=\"...\", pinned=True) 升级它。"
                                    f"不急，你自己决定。\n"
                                )
                                break
            except Exception as e:
                logger.warning(f"recall crystallization hint failed: {e}")

        return {
            "mode": "ok",
            "parts": parts,
            "connection_hint": connection_hint,
            "crystal_hint": crystal_hint,
            "webhook": {"recent": len(recent)},
        }

    @staticmethod
    def context_peek_data(
        conv_buffer: list[str],
        last_auto_retrieval: dict | None,
        config: dict,
    ) -> dict:
        cb_cfg = config.get("context_buffer", {}) or {}
        ws = cb_cfg.get("window_size", 5)
        turns = conv_buffer[-ws:] if conv_buffer else []
        buf_lines = []
        for i, t in enumerate(turns, 1):
            short = t if len(t) <= 220 else t[:220] + "…"
            buf_lines.append(f"[{i}] {short}")
        return {
            "mode": "ok",
            "window_size": ws,
            "turn_count": len(turns),
            "buffer_lines": buf_lines,
            "last_auto_retrieval": last_auto_retrieval,
        }

    async def wander_data(
        self,
        top_k: int = 5,
        force_noise: bool = False,
        strategy: str = "random",
        multi_hop: bool = False,
    ) -> dict:
        if not self.embedding_engine or not self.embedding_engine.enabled:
            return {
                "mode": "disabled",
                "message": "Vector wandering not enabled (embedding.enabled=false or missing API key).",
            }
        if not self.topic_mixer:
            return {"mode": "error", "message": "Topic mixer not configured."}

        tk = max(1, min(int(top_k or 5), 20))
        strat = str(strategy or "random").strip().lower()
        res = await self.topic_mixer.run_wander(
            top_k=tk, force_noise=bool(force_noise), strategy=strat, multi_hop=bool(multi_hop),
        )
        if not res.seed_ids:
            return {
                "mode": "no_seeds",
                "message": "No eligible wander candidates (check min_interest, min_idle_days, or embedding availability).",
            }
        if not res.hits:
            seed_preview = ",".join(res.seed_ids[:3])
            return {
                "mode": "no_hits",
                "seed_count": len(res.seed_ids),
                "seed_preview": seed_preview,
            }

        seed_tag = f"[wander:{','.join(res.seed_ids)}] "
        hits: list[dict] = []
        token_budget = 12000
        for h in res.hits:
            if token_budget <= 0:
                break
            card = None
            if self.card_store:
                try:
                    card = self.card_store.get(h.item_id)
                except Exception:
                    card = None
            if card and card.get("pinned"):
                continue
            if card:
                cid = str(card.get("id") or h.item_id)
                title = str(card.get("title") or cid)
                summary = str(card.get("summary") or card.get("excerpt") or "").strip().replace("\n", " ")
                if len(summary) > 280:
                    summary = summary[:280] + "…"
                cat = str(card.get("category") or "未分类")
                body = f"{title}：{summary}" if summary else title
                line = f"{seed_tag}[sim:{h.similarity:.3f}] [card_id:{cid}] [{cat}] {body}"
            else:
                excerpt = (h.excerpt or "")[:300]
                line = (
                    f"{seed_tag}[sim:{h.similarity:.3f}] [card_id:{h.item_id}] "
                    f"[{h.category or '未分类'}] {h.title}: {excerpt}"
                )
            tok = count_tokens_approx(line)
            if tok > token_budget:
                break
            hits.append({"line": line, "tokens": tok, "item_id": h.item_id})
            token_budget -= tok

        return {
            "mode": "ok" if hits else "filtered_empty",
            "seed_ids": res.seed_ids,
            "strategy": strat,
            "multi_hop": bool(multi_hop),
            "force_noise": bool(force_noise),
            "hits": hits,
        }

    async def spread_data(self, seed_ids_str: str = "") -> dict:
        ids = [s.strip() for s in (seed_ids_str or "").split(",") if s.strip()]
        if not ids:
            return {"mode": "error", "message": '请提供 card_id，用法: spread("card_id1,card_id2")'}

        result = await sa_activate(
            ids, self.config, self.bucket_mgr, self.embedding_engine,
            card_store=self.card_store,
            ember_embedding=self.ember_embedding,
        )
        if not result.activated:
            return {
                "mode": "empty",
                "message": "No nodes activated (graph may be empty or seeds not found).",
            }
        nodes = []
        for node in result.activated[:15]:
            paths_str = (
                " -> ".join(str(p) for p in node.source_paths[:3])
                if node.source_paths else "seed"
            )
            nodes.append({
                "card_id": node.item_id,
                "activation": node.activation,
                "hops": node.hops,
                "is_seed": node.is_seed,
                "title": node.title,
                "paths_str": paths_str,
            })
        return {
            "mode": "ok",
            "count": len(result.activated),
            "max_hops": result.max_hops,
            "effective_decay": result.effective_decay,
            "nodes": nodes,
        }

    async def sleep_data(self, dry_run: bool = False) -> dict:
        if self.sleep_engine is None:
            return {"mode": "disabled", "text": "Sleep engine not initialized, skipping."}
        if self.card_store and self.ember_embedding and getattr(self.ember_embedding, "enabled", False):
            try:
                from sleep import discover_sleep_bridges

                result = await discover_sleep_bridges(
                    self.card_store, self.ember_embedding, self.config,
                )
                lines = [result.message] if result.message else []
                for b in result.bridges or []:
                    kw = ",".join(b.shared_keywords[:4]) if b.shared_keywords else ""
                    extra = f" 标签:{kw}" if kw else ""
                    lines.append(
                        f"[sim:{b.similarity:.3f}] [gap:{b.time_gap_days:.0f}d] "
                        f"[card_id:{b.card_a_id}] {b.card_a_title} ↔ "
                        f"[card_id:{b.card_b_id}] {b.card_b_title}{extra}"
                    )
                if len(lines) <= 1 and not (result.bridges or []):
                    lines.append("没有发现跨切片的语义桥。")
                return {"mode": "ok", "text": "\n".join(lines)}
            except Exception as e:
                logger.warning("sleep_data card bridges failed: %s", e)
                return {"mode": "error", "text": ""}
        import asyncio
        dr = bool(dry_run)
        loop = asyncio.get_running_loop()

        def _run_sleep_in_worker():
            worker_loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(worker_loop)
                return worker_loop.run_until_complete(
                    self.sleep_engine.run_sleep(dry_run=dr),
                )
            finally:
                worker_loop.close()

        try:
            text = await loop.run_in_executor(None, _run_sleep_in_worker)
            return {"mode": "ok", "text": text or ""}
        except Exception as e:
            logger.warning("sleep_data failed: %s", e)
            return {"mode": "error", "text": ""}

    def tick_data(self, n: int = 1) -> dict:
        try:
            state = self.subjective_time.advance(max(1, int(n)))
            return {"mode": "ok", "state": state}
        except Exception as e:
            return {"mode": "error", "message": f"tick failed: {e}"}

    def session_mode_data(self, mode: str = "") -> dict:
        from subjective_time import VALID_MODES
        try:
            if mode and str(mode).strip():
                state = self.subjective_time.set_mode(str(mode).strip())
            else:
                state = self.subjective_time.get_state()
            return {"mode": "ok", "state": state, "valid_modes": list(VALID_MODES)}
        except ValueError as e:
            return {"mode": "error", "message": str(e)}
        except Exception as e:
            return {"mode": "error", "message": f"session_mode failed: {e}"}
