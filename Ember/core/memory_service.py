# ============================================================
# Module: Memory Service (memory_service.py)
# Shared memory tool implementations for web chat (mirrors MCP semantics).
# hold_with_merge() unifies merge-at-write vs create+dedup across MCP and REST.
# ============================================================

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from bucket_manager import BucketManager
    from decay_engine import DecayEngine
    from dedup_engine import DedupEngine
    from dehydrator import Dehydrator
    from embedding_engine import EmbeddingEngine
    from subjective_time import SubjectiveTimeEngine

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
                "记住一条值得保留的信息（事件、偏好、事实）。"
                "闲聊、重复、短期请求不必存。feel=True 写感受类记忆。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "要记住的内容"},
                    "importance": {"type": "integer", "description": "重要度 1-10，默认 5"},
                    "feel": {"type": "boolean", "description": "是否为 feel 类型感受记忆"},
                    "source_bucket": {"type": "string", "description": "feel 时关联的源记忆 bucket_id"},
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
            "description": "整理较长内容（日记、多条信息）为一条或多条记忆。短内容用 hold 即可。",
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
    ):
        self.config = config
        self.bucket_mgr = bucket_mgr
        self.dehydrator = dehydrator
        self.embedding_engine = embedding_engine
        self.decay_engine = decay_engine
        self.subjective_time = subjective_time
        self.dedup_engine = dedup_engine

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
    ) -> tuple[str, bool]:
        """
        Merge into a similar bucket or create a new one.
        When memory.merge_at_write is false, always create and schedule dedup.
        Returns (bucket_id_or_name, is_merged).
        """
        from dedup_engine import _extract_missing_keywords
        from name_writeback import write_back_name_if_needed

        if self._merge_at_write_enabled():
            try:
                existing = await self.bucket_mgr.search(
                    content, limit=1, domain_filter=domain or None,
                )
            except Exception as e:
                logger.warning(f"Search for merge failed, creating new: {e}")
                existing = []

            merge_threshold = self.config.get("merge_threshold", 75)
            if existing and existing[0].get("score", 0) > merge_threshold:
                bucket = existing[0]
                if not (bucket["metadata"].get("pinned") or bucket["metadata"].get("protected")):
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

    async def _breath(self, args: dict) -> str:
        query = (args.get("query") or "").strip()
        surf = self.config.get("surfacing", {}) or {}
        top_k = max(1, min(int(args.get("top_k") or 6), 12))
        min_score = float(
            surf.get("min_retrieval_score") or surf.get("min_cosine", 0.8)
        )
        max_idle = float(surf.get("max_idle_days", 14))
        self.subjective_time.advance(1)

        if query:
            hits = await self.bucket_mgr.search_for_surfacing(
                query,
                limit=max(top_k, 8),
                config=self.config,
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
                    await self.bucket_mgr.touch(bid, self.subjective_time.current_tick_for_memory())
                except Exception:
                    pass
                lines.append(f"[bucket_id:{bid}] {name}: {body}")
                if len(lines) >= top_k:
                    break
            return "\n".join(lines) if lines else "未找到与当前话题足够相关的记忆。"

        from utils import within_max_idle_days

        all_b = await self.bucket_mgr.list_all(include_archive=False)
        unresolved = [
            b for b in all_b
            if not b.get("metadata", {}).get("resolved")
            and b.get("metadata", {}).get("type") not in ("permanent", "feel")
            and not b.get("metadata", {}).get("pinned")
            and not b.get("metadata", {}).get("protected")
            and within_max_idle_days(b.get("metadata", {}), max_idle)
        ]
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
            lines.append(f"📌 [bucket_id:{b['id']}] {m.get('name', b['id'])}: {(b.get('content') or '')[:200]}")
        for b in scored:
            m = b.get("metadata", {})
            lines.append(f"[bucket_id:{b['id']}] {m.get('name', b['id'])}: {(b.get('content') or '')[:200]}")
        return "\n".join(lines) if lines else "近期没有需要浮现的记忆。"

    async def _hold(self, args: dict) -> str:
        content = (args.get("content") or "").strip()
        if not content or len(content) < 4:
            return "内容过短，未存储。"
        if len(content) > 2000:
            return "内容较长，请使用 grow 工具。"

        feel = bool(args.get("feel", False))
        importance = max(1, min(10, int(args.get("importance") or 5)))
        source_bucket = (args.get("source_bucket") or "").strip()

        try:
            analysis = await self.dehydrator.analyze(content)
        except Exception:
            analysis = {
                "domain": ["未分类"], "valence": 0.5, "arousal": 0.3,
                "tags": [], "suggested_name": "",
            }

        domain = analysis.get("domain", ["未分类"])
        tags = analysis.get("tags", [])
        valence = float(analysis.get("valence", 0.5))
        arousal = float(analysis.get("arousal", 0.3))
        name = analysis.get("suggested_name") or None

        bucket_type = "feel" if feel else "dynamic"
        if feel:
            importance = max(importance, 6)

        if feel:
            bucket_id = await self.bucket_mgr.create(
                content=content,
                tags=tags,
                importance=importance,
                domain=domain,
                valence=valence,
                arousal=arousal,
                name=name,
                bucket_type=bucket_type,
                mode=self.subjective_time.mode,
                created_tick=self.subjective_time.current_tick_for_memory(),
            )
            self.subjective_time.advance(1)
            try:
                if self.embedding_engine and self.embedding_engine.enabled:
                    bucket_obj = await self.bucket_mgr.get(bucket_id)
                    embed_text = (
                        (bucket_obj.get("metadata") or {}).get("embedding_text")
                        if bucket_obj else None
                    )
                    await self.embedding_engine.generate_and_store(bucket_id, embed_text or content)
            except Exception:
                pass
        else:
            bucket_id, _is_merged = await self.hold_with_merge(
                content=content,
                tags=tags,
                importance=importance,
                domain=domain,
                valence=valence,
                arousal=arousal,
                name=name or "",
                bucket_type=bucket_type,
            )

        if feel and source_bucket:
            try:
                await self.bucket_mgr.update(source_bucket, digested=True)
            except Exception:
                pass

        label = "感受" if feel else "记忆"
        return f"已记录{label} → {name or bucket_id} [{','.join(domain)}] id={bucket_id}"

    async def _trace(self, args: dict) -> str:
        bucket_id = (args.get("bucket_id") or "").strip()
        if not bucket_id:
            return "请提供 bucket_id。"

        if args.get("delete"):
            ok = await self.bucket_mgr.delete(bucket_id)
            if ok and self.embedding_engine:
                self.embedding_engine.delete_embedding(bucket_id)
            return f"已删除 {bucket_id}" if ok else f"未找到 {bucket_id}"

        bucket = await self.bucket_mgr.get(bucket_id)
        if not bucket:
            return f"未找到 {bucket_id}"

        updates: dict = {}
        if args.get("content"):
            updates["content"] = str(args["content"])
        imp = args.get("importance")
        if isinstance(imp, int) and 1 <= imp <= 10:
            updates["importance"] = imp
        for k in ("resolved", "pinned"):
            v = args.get(k)
            if v in (0, 1):
                updates[k] = bool(v)
                if k == "pinned" and v == 1:
                    updates["importance"] = 10
        if "ref" in args and args.get("ref") is not None:
            updates["ref"] = str(args["ref"]).strip()

        if not updates:
            return "没有需要修改的字段。"

        ok = await self.bucket_mgr.update(bucket_id, **updates)
        if not ok:
            return f"修改失败: {bucket_id}"
        if "content" in updates and self.embedding_engine:
            try:
                await self.embedding_engine.generate_and_store(bucket_id, updates["content"])
            except Exception:
                pass
        return f"已更新 {bucket_id}: {', '.join(updates.keys())}"

    async def _grow(self, args: dict) -> str:
        content = (args.get("content") or "").strip()
        if not content:
            return "内容为空。"

        if len(content) < 80:
            return await self._hold({"content": content, "importance": 5})

        try:
            items = await self.dehydrator.digest(content)
        except Exception as e:
            logger.warning(f"grow digest failed: {e}")
            return await self._hold({"content": content, "importance": 6})

        if not items:
            return await self._hold({"content": content, "importance": 6})

        results = []
        for item in items[:6]:
            text = (item.get("content") or item.get("summary") or "").strip()
            if not text:
                continue
            res = await self._hold({
                "content": text,
                "importance": int(item.get("importance", 5)) if isinstance(item.get("importance"), int) else 5,
            })
            results.append(res)
        return f"整理 {len(results)} 条:\n" + "\n".join(results) if results else "未能拆分出有效记忆。"
