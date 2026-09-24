# ============================================================
# Module: Memory Service (memory_service.py)
# Shared memory tool implementations for web chat (mirrors MCP semantics).
# CardStore-only write/read paths (legacy bucket rail removed in cleanup A2).
# ============================================================

from __future__ import annotations

import logging

from tool_formatters import (
    format_breath_chat_text,
    format_grow_chat_text,
    format_hold_chat_text,
    format_trace_chat_text,
)
from utils import (
    MemoryImmutableError,
    count_tokens_approx,
    normalize_project_id,
)
from spreading_activation import activate as sa_activate
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from dehydrator import Dehydrator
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
                "修改或删除记忆卡片。pinned=1 钉选，importance 1-10。"
                "delete=true 仅用于高度重复、错误或用户明确要求删除。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string", "description": "记忆卡片 id"},
                    "bucket_id": {"type": "string", "description": "同 card_id（兼容旧调用）"},
                    "content": {"type": "string", "description": "替换正文"},
                    "pinned": {"type": "integer", "description": "1 钉选，0 取消"},
                    "importance": {"type": "integer", "description": "1-10"},
                    "delete": {"type": "boolean"},
                },
                "required": [],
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
        dehydrator: "Dehydrator",
        subjective_time: "SubjectiveTimeEngine",
        *,
        query_expander: "QueryExpander | None" = None,
        llm_reranker: "LLMReranker | None" = None,
        topic_mixer: Any = None,
        card_store: Any = None,
        ember_embedding: Any = None,
        sleep_engine: Any = None,
        surfacing_hub: Any = None,
        card_decay: Any = None,
    ):
        self.config = config
        self.surfacing_hub = surfacing_hub
        self.dehydrator = dehydrator
        self.subjective_time = subjective_time
        self.query_expander = query_expander
        self.llm_reranker = llm_reranker
        self.topic_mixer = topic_mixer
        self.card_store = card_store
        self.ember_embedding = ember_embedding
        self.sleep_engine = sleep_engine
        self.card_decay = card_decay

    async def execute_tool(self, name: str, args: dict[str, Any]) -> str:
        if self.card_decay:
            await self.card_decay.ensure_started()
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

        return await self._emerge_card_data(
            query,
            max_tokens=max_tokens,
            max_results=max_results,
            importance_min=importance_min,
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
        if not self.card_store:
            return {"mode": "error", "message": "记忆卡片服务未就绪。"}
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

    @staticmethod
    def _format_chat_surfacing_hit(h: dict) -> str:
        cid = str(h.get("card_id") or h.get("id") or "")
        meta = h.get("metadata") or {}
        title = (
            str(h.get("title") or meta.get("name") or cid).strip() or cid
        )
        body = (h.get("content") or h.get("summary") or "")[:280]
        prefix = "📌 " if h.get("pinned") or meta.get("pinned") else ""
        return f"{prefix}[card_id:{cid}] {title}: {body}"

    async def _breath_chat_data(
        self, query: str, *, top_k: int, project_id: str = "",
        isolate_projects: bool = False,
    ) -> dict:
        if not self.card_store or not self.surfacing_hub:
            return {"mode": "error", "message": "记忆卡片服务未就绪。"}

        surf = self.config.get("surfacing", {}) or {}
        min_score = float(
            surf.get("min_retrieval_score") or surf.get("min_cosine", 0.8)
        )

        if query:
            hits = await self.surfacing_hub.search(
                query,
                limit=max(top_k, 8),
                config=self.config,
                project_id=project_id,
            )
            hits = self._filter_hits_for_project(
                hits, project_id=project_id, isolate_projects=isolate_projects,
            )
            lines = []
            for h in hits:
                if float(h.get("retrieval_score") or 0.0) < min_score:
                    continue
                lines.append(self._format_chat_surfacing_hit(h))
                if len(lines) >= top_k:
                    break
            return {
                "mode": "chat_query",
                "lines": lines,
                "empty_message": "未找到与当前话题足够相关的记忆。",
            }

        from memory_scope import item_project_id

        cards = list(self.card_store.list_all())
        if project_id:
            pid = normalize_project_id(project_id)
            cards = [c for c in cards if item_project_id(c) == pid]
            cards.sort(
                key=lambda c: float(c.get("score") or c.get("importance") or 0),
                reverse=True,
            )
            lines = [self._format_card_emerge_line(c) for c in cards[:top_k]]
            return {
                "mode": "chat_project_replay",
                "lines": lines,
                "empty_message": f"项目「{project_id}」暂无记忆。",
            }

        pinned = [
            c for c in cards
            if c.get("pinned") or float(c.get("importance") or 0) >= 0.8
        ]
        dynamic = [
            c for c in cards
            if c not in pinned
        ]
        dynamic.sort(
            key=lambda c: float(c.get("score") or c.get("importance") or 0),
            reverse=True,
        )
        lines = [self._format_card_emerge_line(c) for c in pinned[:3]]
        for c in dynamic:
            if len(lines) >= top_k + 3:
                break
            lines.append(self._format_card_emerge_line(c))
        return {
            "mode": "chat_surfacing",
            "lines": lines[: top_k + 3],
            "empty_message": "近期没有需要浮现的记忆。",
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
        if not content or not content.strip():
            msg = "内容过短，未存储。" if for_chat else "内容为空，无法存储。"
            return {"mode": "error", "message": msg}

        content = content.strip()
        if for_chat and len(content) < 4:
            return {"mode": "error", "message": "内容过短，未存储。"}

        if not self.card_store:
            return {"mode": "error", "message": "记忆卡片服务未就绪。"}

        importance = max(1, min(10, importance))
        extra_tags = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
        norm_pid = normalize_project_id(project_id)

        return await self._hold_card(
            content,
            tags=extra_tags,
            importance=importance,
            pinned=pinned,
            project_id=norm_pid,
            for_chat=for_chat,
        )

    async def _trace(self, args: dict) -> str:
        card_id = (
            (args.get("card_id") or args.get("bucket_id") or "").strip()
        )
        data = await self.trace_data(
            card_id=card_id,
            content=str(args["content"]) if args.get("content") else "",
            importance=int(args["importance"]) if isinstance(args.get("importance"), int) else -1,
            pinned=int(args["pinned"]) if args.get("pinned") in (0, 1) else -1,
            delete=bool(args.get("delete", False)),
            for_chat=True,
        )
        return format_trace_chat_text(data)

    async def trace_data(
        self,
        card_id: str = "",
        *,
        bucket_id: str = "",
        importance: int = -1,
        pinned: int = -1,
        content: str = "",
        delete: bool = False,
        for_chat: bool = False,
        **_: Any,
    ) -> dict:
        cid = (card_id or bucket_id or "").strip()
        if not cid:
            return {
                "mode": "error",
                "message": "请提供 card_id。" if for_chat else "请提供有效的 card_id。",
            }
        if not self.card_store:
            return {"mode": "error", "message": "记忆卡片服务未就绪。"}

        ids = {"card_id": cid, "bucket_id": cid}

        if delete:
            try:
                ok = bool(self.card_store.delete(cid))
            except MemoryImmutableError as e:
                return {"mode": "forbidden", "message": str(e), **ids}
            except Exception:
                ok = False
            if ok and self.ember_embedding:
                try:
                    await self.ember_embedding.delete_embedding(cid)
                except Exception:
                    pass
            return {"mode": "deleted" if ok else "not_found", **ids, "mcp": not for_chat}

        card = self.card_store.get(cid)
        if not card:
            return {"mode": "not_found", **ids}

        changed: list[str] = []
        if content:
            card["content"] = content
            card["excerpt"] = content
            card["summary"] = content.strip().split("\n", 1)[0].strip()[:120]
            changed.append("content")
        if isinstance(importance, int) and 1 <= importance <= 10:
            imp = max(0.1, min(1.0, importance / 10.0))
            card["importance"] = imp
            if not card.get("pinned"):
                card["score"] = imp
            changed.append("importance")
        if pinned in (0, 1):
            card["pinned"] = bool(pinned)
            if pinned == 1:
                card["importance"] = max(float(card.get("importance") or 0), 0.8)
                card["score"] = max(float(card.get("score") or 0), 0.8)
            changed.append("pinned")

        if not changed:
            msg = "没有需要修改的字段。" if for_chat else "没有任何字段需要修改。"
            return {"mode": "noop", "message": msg, **ids}

        try:
            self.card_store.save(card)
        except MemoryImmutableError as e:
            return {"mode": "forbidden", "message": str(e), **ids}

        if "content" in changed:
            await self._embed_card(card)

        payload = {
            "mode": "updated",
            "fields": changed,
            "updates": dict.fromkeys(changed, True),
            **ids,
        }
        return payload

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
        return await self.hold_data(
            content, for_chat=for_chat, project_id=project_id,
        )

    async def pulse_data(
        self, include_archive: bool = False, *, decay_running: bool = False,
    ) -> dict:
        del include_archive
        if not self.card_store:
            return {"mode": "error", "message": "记忆卡片服务未就绪。"}

        try:
            card_ids = [
                cid for cid in self.card_store.list_ids()
                if cid and not str(cid).startswith("_")
            ]
        except Exception as e:
            return {"mode": "error", "message": f"获取系统状态失败: {e}"}

        chain_count = 0
        try:
            from chain_store import ChainStore

            chain_count = len(ChainStore(self.config).list_ids())
        except Exception:
            chain_count = 0

        status = {
            "permanent_count": 0,
            "dynamic_count": len(card_ids),
            "archive_count": 0,
            "total_size_kb": 0.0,
            "decay_running": decay_running,
            "card_count": len(card_ids),
            "chain_count": chain_count,
        }

        cards = list(self.card_store.list_all())
        cards.sort(
            key=lambda c: float(c.get("score") or c.get("importance") or 0),
            reverse=True,
        )
        lines = []
        for card in cards[:50]:
            cid = str(card.get("id") or "")
            title = str(card.get("title") or cid)
            cat = str(card.get("category") or "未分类")
            imp = card.get("importance", "?")
            if isinstance(imp, float):
                imp_disp = int(round(imp * 10))
            else:
                imp_disp = imp
            icon = "📌" if card.get("pinned") else "💭"
            lines.append({
                "icon": icon,
                "name": title,
                "bucket_id": cid,
                "card_id": cid,
                "resolved": False,
                "domains": [cat],
                "valence": 0.5,
                "arousal": 0.3,
                "importance": imp_disp,
                "score": float(card.get("score") or 0),
                "tags": list(card.get("topic_labels") or []),
            })

        return {"mode": "ok", "status": status, "lines": lines, "empty": not cards}

    async def recall_data(self) -> dict:
        if self.card_decay:
            await self.card_decay.ensure_started()
        if not self.card_store:
            return {"mode": "error", "message": "记忆系统暂时无法访问。"}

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
        if not self.ember_embedding or not getattr(self.ember_embedding, "enabled", False):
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
            ids,
            self.config,
            None,
            None,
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
