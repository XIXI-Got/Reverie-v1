# ============================================================
# Module: Memory Bucket Manager (bucket_manager.py)
# 模块：记忆桶管理器
#
# CRUD operations, multi-dimensional index search, activation updates
# for memory buckets.
# 记忆桶的增删改查、多维索引搜索、激活更新。
#
# Core design:
# 核心逻辑：
#   - Each bucket = one Markdown file (YAML frontmatter + body)
#     每个记忆桶 = 一个 Markdown 文件
#   - Storage by type: permanent / dynamic / archive
#     存储按类型分目录
#   - Multi-dimensional soft index: domain + valence/arousal + fuzzy text
#     多维软索引：主题域 + 情感坐标 + 文本模糊匹配
#   - Search strategy: domain pre-filter → weighted multi-dim ranking
#     搜索策略：主题域预筛 → 多维加权精排
#   - Emotion coordinates based on Russell circumplex model:
#     情感坐标基于环形情感模型（Russell circumplex）：
#       valence (0~1): 0=negative → 1=positive
#       arousal (0~1): 0=calm → 1=excited
#
# Depended on by: server.py, decay_engine.py
# 被谁依赖：server.py, decay_engine.py
# ============================================================

import os
import re
import math
import json
import base64
import logging
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import frontmatter
from rapidfuzz import fuzz

from bucket_meta_index import BucketMetaIndex
from utils import (
    generate_bucket_id,
    sanitize_name,
    safe_path,
    now_iso,
    clamp_score,
    MemoryImmutableError,
    normalize_project_id,
    validate_x_meta,
    split_content_by_semantic_boundaries,
    cross_process_file_lock,
    # Phase 7 retrieval
    compute_retrieval_scores,
    compute_bm25_scores,
    recency_multiplier,
    fuse_scores,
    SimpleBM25,
    _safe_days_since,
)

logger = logging.getLogger("ember.bucket")


class BucketManager:
    """
    Memory bucket manager — entry point for all bucket CRUD operations.
    Buckets are stored as Markdown files with YAML frontmatter for metadata
    and body for content. Natively compatible with Obsidian browsing/editing.
    记忆桶管理器 —— 所有桶的 CRUD 操作入口。
    桶以 Markdown 文件存储，YAML frontmatter 存元数据，正文存内容。
    天然兼容 Obsidian 直接浏览和编辑。
    """

    # custom_scores 维度评分（0~1），非 tags；待办/actionability 另建体系
    SCORE_DIMENSIONS = ("interest", "inspiration", "openness", "certainty", "novelty")
    SCORE_CLAMP_KEYS = frozenset({
        "confidence", "feedback_score", "certainty", "interest",
        "inspiration", "openness", "novelty",
    })
    COUNT_SCORE_KEYS = frozenset({"feedback_count", "retrieval_count", "version"})
    VALID_BUCKET_TYPES = frozenset({
        "dynamic", "permanent", "feel", "knowledge", "chunk", "decision",
    })

    def __init__(self, config: dict, embedding_engine=None):
        # --- Read storage paths from config / 从配置中读取存储路径 ---
        self.base_dir = config["buckets_dir"]
        self.permanent_dir = os.path.join(self.base_dir, "permanent")
        self.dynamic_dir = os.path.join(self.base_dir, "dynamic")
        self.archive_dir = os.path.join(self.base_dir, "archive")
        self.feel_dir = os.path.join(self.base_dir, "feel")
        self.knowledge_dir = os.path.join(self.base_dir, "knowledge")  # Phase X: dual knowledge engine
        self.fuzzy_threshold = config.get("matching", {}).get("fuzzy_threshold", 50)
        self.max_results = config.get("matching", {}).get("max_results", 5)

        # --- Wikilink config / 双链配置 ---
        wikilink_cfg = config.get("wikilink", {})
        self.wikilink_enabled = wikilink_cfg.get("enabled", True)
        self.wikilink_use_tags = wikilink_cfg.get("use_tags", False)
        self.wikilink_use_domain = wikilink_cfg.get("use_domain", True)
        self.wikilink_use_auto_keywords = wikilink_cfg.get("use_auto_keywords", True)
        self.wikilink_auto_top_k = wikilink_cfg.get("auto_top_k", 8)
        self.wikilink_min_len = wikilink_cfg.get("min_keyword_len", 2)
        self.wikilink_exclude_keywords = set(wikilink_cfg.get("exclude_keywords", []))
        self.wikilink_stopwords = {
            "的", "了", "在", "是", "我", "有", "和", "就", "不", "人",
            "都", "一个", "上", "也", "很", "到", "说", "要", "去",
            "你", "会", "着", "没有", "看", "好", "自己", "这", "他", "她",
            "我们", "你们", "他们", "然后", "今天", "昨天", "明天", "一下",
            "the", "and", "for", "are", "but", "not", "you", "all", "can",
            "had", "her", "was", "one", "our", "out", "has", "have", "with",
            "this", "that", "from", "they", "been", "said", "will", "each",
        }
        self.wikilink_stopwords |= {w.lower() for w in self.wikilink_exclude_keywords}

        # --- Search scoring weights / 检索权重配置 ---
        scoring = config.get("scoring_weights", {})
        self.w_topic = scoring.get("topic_relevance", 4.0)
        self.w_emotion = scoring.get("emotion_resonance", 2.0)
        self.w_time = scoring.get("time_proximity", 1.5)
        self.w_importance = scoring.get("importance", 1.0)
        self.content_weight = scoring.get("content_weight", 1.0)  # body×1, per spec

        # --- Phase 1: Custom tag weights loaded from weight_formula (no hardcode) ---
        wf = config.get("weight_formula", {})
        self.custom_tag_base = wf.get("custom_tag_base", 0.0)
        self.custom_tag_weights = wf.get("custom_tag_weights", {
            "interest": 3.0,
            "inspiration": 2.5,
            "openness": 2.0,
            "certainty": 1.0,
            "novelty": 1.5,
        })
        self.domain_tag_bonus = wf.get("domain_tag_bonus", 0.8)
        self.source_type_weights = wf.get("source_type_weights", {"legacy": 1.0})

        # --- Optional embedding engine for pre-filtering / 可选 embedding 引擎，用于预筛候选集 ---
        self.embedding_engine = embedding_engine

        # --- Phase 2 chunk config (for long content hierarchical storage) ---
        self.chunk_config = config.get("chunk", {})
        self.dehydrator_enabled = bool(config.get("dehydrator", {}).get("enabled", False))

        # --- Phase 7: retrieval optimization params (for hybrid_search) ---
        self.retrieval_cfg = config.get("retrieval", {}) or {}

        # --- T6: SQLite frontmatter index for fast listing/pagination ---
        meta_cfg = config.get("bucket_meta_index", {}) or {}
        self.meta_index_enabled = meta_cfg.get("enabled", True)
        self.meta_index = (
            BucketMetaIndex(self.base_dir, self.archive_dir)
            if self.meta_index_enabled
            else None
        )

        # --- Auto-detect index inflation: rebuild if index >> actual files ---
        if self.meta_index and os.path.isdir(self.base_dir):
            try:
                file_count = sum(
                    1 for p in self._iter_bucket_file_paths(include_archive=False)
                )
                idx_count = self.meta_index.row_count(include_archive=False)
                if idx_count > 0 and (file_count == 0 or idx_count > file_count * 1.5):
                    logger.warning(
                        f"bucket_meta index inflated: {idx_count} entries vs {file_count} files; rebuilding"
                    )
                    self.meta_index.rebuild(
                        self._collect_list_entries(include_archive=False)
                    )
                    logger.info("bucket_meta index rebuilt after inflation detected")
            except Exception as e:
                logger.warning(f"bucket_meta auto-detect skipped: {e}")

        # --- T11: memory correction / feedback loop ---
        mem_fb = (config.get("memory", {}) or {}).get("feedback", {}) or {}
        know_fb = config.get("knowledge", {}) or {}
        self.feedback_boost = float(mem_fb.get("boost", know_fb.get("feedback_boost", 0.1)))
        self.feedback_penalty = float(mem_fb.get("penalty", know_fb.get("feedback_penalty", 0.05)))
        self.feedback_wrong_penalty = float(mem_fb.get("wrong_penalty", 0.2))

    # ---------------------------------------------------------
    # Create a new bucket
    # 创建新桶
    # Write content and metadata into a .md file
    # 将内容和元数据写入一个 .md 文件
    # ---------------------------------------------------------
    async def create(
        self,
        content: str,
        tags: list[str] = None,
        importance: int = 5,
        domain: list[str] = None,
        valence: float = 0.5,
        arousal: float = 0.3,
        bucket_type: str = "dynamic",
        name: str = None,
        pinned: bool = False,
        protected: bool = False,
        custom_scores: dict = None,   # 维度评分（五维 0~1，非 tags）
        # Phase 2: chunk hierarchy (for long memory split)
        parent_id: str = None,
        chunk_index: int = None,
        chunk_count: int = None,
        source: str = None,
        mode: str = None,
        created_tick: int = None,
        ref: str = None,
        embedding_text: str = None,
        project_id: str = "",
        x_meta: dict | None = None,
    ) -> str:
        """
        Create a new memory bucket, return bucket ID.
        创建一个新的记忆桶，返回桶 ID。

        bucket_type must be one of VALID_BUCKET_TYPES. ``decision`` stores under
        dynamic/ (same as dynamic) and marks structured project decisions.

        pinned/protected=True: bucket won't be merged, decayed, or have importance changed.
        Importance is locked to 10 for pinned/protected buckets.
        pinned/protected 桶不参与合并与衰减，importance 强制锁定为 10。

        custom_scores: 维度评分 dict（interest/inspiration/openness/certainty/novelty）。
        See SCHEMA.md §2.7 for fields and defaults.

        Decision memories (type=decision) store structured fields in x_meta only
        (no new frontmatter keys). Convention::

            type: decision
            project_id: <agent project>
            resolved: false          # false = still_valid; true = superseded
            x_meta:
              why: "<rationale>"
              alternatives: ["<option B>", ...]
              outcome: ""             # fill later via trace / update
              session_id: "<session>"

        ``still_valid`` is not a separate field: ``resolved=false`` means the
        decision is still in effect; flip with trace(resolved=1) when obsolete.
        """
        bucket_type = str(bucket_type or "dynamic").strip().lower()
        if bucket_type not in self.VALID_BUCKET_TYPES:
            raise ValueError(
                f"Invalid bucket_type {bucket_type!r}; "
                f"must be one of {sorted(self.VALID_BUCKET_TYPES)}"
            )
        bucket_id = generate_bucket_id()
        bucket_name = sanitize_name(name) if name else bucket_id
        # feel buckets are allowed to have empty domain; others default to ["未分类"]
        if bucket_type == "feel":
            domain = domain if domain is not None else []
        else:
            domain = domain or ["未分类"]
        tags = tags or []
        linked_content = content  # wikilink injection disabled; LLM adds [[]] via prompt

        # --- Phase 2: Long content auto-split into chunk hierarchy (hold/grow write path) ---
        # --- 长内容自动分层：> chunk.max_chars 时按语义边界切分，每个 chunk 独立文件 ---
        if bucket_type != "feel":
            max_chars = int(self.chunk_config.get("max_chars", 0) or 0)
            if max_chars > 0 and len((content or "").strip()) > max_chars:
                return await self._create_long_as_chunks(
                    content=content,
                    tags=tags,
                    importance=importance,
                    domain=domain,
                    valence=valence,
                    arousal=arousal,
                    bucket_type=bucket_type,
                    name=name,
                    pinned=pinned,
                    protected=protected,
                    custom_scores=custom_scores,
                    parent_id=parent_id,
                    chunk_index=chunk_index,
                    chunk_count=chunk_count,
                    source=source,
                )

        # --- Pinned/protected buckets: lock importance to 10 ---
        # --- 钉选/保护桶：importance 强制锁定为 10 ---
        if pinned or protected:
            importance = 10

        # --- Build YAML frontmatter metadata / 构建元数据 ---
        # Phase 1: always write schema_version + custom_scores (with defaults)
        # Phase 2: chunk fields + conditional custom_scores (only main/0 has full; child chunks omit per example)
        is_child_chunk = (bucket_type == "chunk" or parent_id is not None) and (chunk_index is not None and int(chunk_index) > 0)
        metadata = {
            "id": bucket_id,
            "name": bucket_name,
            "tags": tags,
            "domain": domain,
            "valence": max(0.0, min(1.0, valence)),
            "arousal": max(0.0, min(1.0, arousal)),
            "importance": max(1, min(10, importance)),
            "type": "chunk" if (bucket_type == "chunk" or parent_id is not None) else bucket_type,
            "created": now_iso(),
            "last_active": now_iso(),
            "activation_count": 0,
            "schema_version": "x-1.0",
        }
        if ref and str(ref).strip():
            metadata["ref"] = str(ref).strip().lower().removeprefix("ref:")
        if not is_child_chunk:
            metadata["custom_scores"] = self._ensure_custom_scores_defaults(custom_scores)
        if parent_id:
            metadata["parent_id"] = parent_id
        if chunk_index is not None:
            metadata["chunk_index"] = int(chunk_index)
        if chunk_count is not None:
            metadata["chunk_count"] = int(chunk_count)
        if source:
            metadata["source"] = source
        if mode:
            metadata["mode"] = mode
        if created_tick is not None:
            metadata["created_tick"] = int(created_tick)
            metadata["last_active_tick"] = int(created_tick)
        if embedding_text is not None and str(embedding_text).strip():
            metadata["embedding_text"] = str(embedding_text).strip()
        if pinned:
            metadata["pinned"] = True
        if protected:
            metadata["protected"] = True
        norm_project_id = normalize_project_id(project_id)
        if norm_project_id:
            metadata["project_id"] = norm_project_id
        validated_x_meta = validate_x_meta(x_meta)
        if validated_x_meta:
            metadata["x_meta"] = validated_x_meta

        # --- Assemble Markdown file (frontmatter + body) ---
        # --- 组装 Markdown 文件 ---
        post = frontmatter.Post(linked_content, **metadata)

        # --- Choose directory by type + primary domain ---
        # --- 按类型 + 主题域选择存储目录 ---
        if bucket_type == "permanent" or pinned:
            type_dir = self.permanent_dir
            if pinned and bucket_type != "permanent":
                metadata["type"] = "permanent"
        elif bucket_type == "feel":
            type_dir = self.feel_dir
        elif bucket_type == "knowledge":
            type_dir = self.knowledge_dir
        else:
            type_dir = self.dynamic_dir
        if bucket_type == "feel":
            primary_domain = "沉淀物"  # feel subfolder name
        else:
            primary_domain = sanitize_name(domain[0]) if domain else "未分类"
        target_dir = os.path.join(type_dir, primary_domain)
        os.makedirs(target_dir, exist_ok=True)

        # --- Filename: readable_name_bucketID.md (Obsidian friendly) ---
        # --- 文件名：可读名称_桶ID.md ---
        if bucket_name and bucket_name != bucket_id:
            filename = f"{bucket_name}_{bucket_id}.md"
        else:
            filename = f"{bucket_id}.md"
        file_path = safe_path(target_dir, filename)

        try:
            with cross_process_file_lock(file_path):
                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(frontmatter.dumps(post))
        except OSError as e:
            logger.error(f"Failed to write bucket file / 写入桶文件失败: {file_path}: {e}")
            raise

        logger.info(
            f"Created bucket / 创建记忆桶: {bucket_id} ({bucket_name}) → {primary_domain}/"
            + (" [PINNED]" if pinned else "") + (" [PROTECTED]" if protected else "")
        )
        self._index_upsert_file(file_path)
        try:
            from audit_hooks import after_bucket_write
            await after_bucket_write(self, bucket_id, "create")
        except Exception:
            pass
        return bucket_id

    # ---------------------------------------------------------
    # Phase 2 internal: create long content as chunk group (called from create auto-dispatch)
    # 长内容 → chunk 分层组（index0 为主桶，保留完整 custom_scores；子 chunk 仅必要字段）
    # ---------------------------------------------------------
    async def _create_long_as_chunks(self, content: str, **kwargs) -> str:
        """Split >max_chars content into semantic chunks, write each as independent bucket file (type=chunk).
        First (index=0) acts as main bucket with full metadata/custom_scores.
        Returns the parent_id (first chunk's id).
        """
        max_chars = int(self.chunk_config.get("max_chars", 1500) or 1500)
        parts = split_content_by_semantic_boundaries(content, max_chars)
        if not parts:
            # fallback empty
            return await self.create(content="", **{k: v for k, v in kwargs.items() if k not in ("content",)})
        N = len(parts)
        chunk_ids = [generate_bucket_id() for _ in range(N)]
        parent_id = chunk_ids[0]
        base = {k: v for k, v in kwargs.items() if k not in ("content", "parent_id", "chunk_index", "chunk_count", "bucket_type", "name", "custom_scores", "source", "pinned", "protected")}
        created = None
        for i, part in enumerate(parts):
            is_main = (i == 0)
            cname = (kwargs.get("name") or "longmem") + (f" (Chunk {i+1}/{N})" if N > 1 else "")
            cs = None if not is_main else kwargs.get("custom_scores")
            try:
                cid = await self.create(
                    content=part,
                    **base,
                    name=cname,
                    bucket_type="chunk",
                    parent_id=parent_id,
                    chunk_index=i,
                    chunk_count=N,
                    custom_scores=cs,
                    source=kwargs.get("source") or "hold/grow",
                    pinned=kwargs.get("pinned", False),
                    protected=kwargs.get("protected", False),
                )
                if i == 0:
                    created = cid
                if self.embedding_engine:
                    try:
                        await self.embedding_engine.enqueue_write(cid, part)
                    except Exception:
                        pass
            except Exception as e:
                logger.error(f"Long-chunk create failed at idx={i}/{N}: {e}")
                if i == 0:
                    raise
        logger.info(f"Phase2 long split: {N} chunks, parent_id={parent_id}, max_chars={max_chars}")
        return created or parent_id

    # ---------------------------------------------------------
    # Read bucket content
    # 读取桶内容
    # Returns {"id", "metadata", "content", "path"} or None
    # ---------------------------------------------------------
    async def get(self, bucket_id: str) -> Optional[dict]:
        """
        Read a single bucket by ID.
        根据 ID 读取单个桶。
        """
        if not bucket_id or not isinstance(bucket_id, str):
            return None
        file_path = self._find_bucket_file(bucket_id)
        if not file_path:
            return None
        return self._load_bucket(file_path)

    # ---------------------------------------------------------
    # Move bucket between directories
    # 在目录间移动桶文件
    # ---------------------------------------------------------
    def _move_bucket(self, file_path: str, target_type_dir: str, domain: list[str] = None) -> str:
        """
        Move a bucket file to a new type directory, preserving domain subfolder.
        Returns new file path.
        """
        primary_domain = sanitize_name(domain[0]) if domain else "未分类"
        target_dir = os.path.join(target_type_dir, primary_domain)
        os.makedirs(target_dir, exist_ok=True)
        filename = os.path.basename(file_path)
        new_path = safe_path(target_dir, filename)
        if os.path.normpath(file_path) != os.path.normpath(new_path):
            os.rename(file_path, new_path)
            logger.info(f"Moved bucket / 移动记忆桶: {filename} → {target_dir}/")
        return new_path

    # ---------------------------------------------------------
    # Update bucket
    # 更新桶
    # Supports: content, tags, importance, valence, arousal, name, resolved
    # ---------------------------------------------------------
    @staticmethod
    def _reject_if_immutable(post, bucket_id: str) -> None:
        if post.get("immutable"):
            raise MemoryImmutableError(bucket_id)

    async def set_immutable(self, bucket_id: str, on: bool) -> bool:
        """Toggle immutable flag via dedicated path (bypasses normal update guard)."""
        file_path = self._find_bucket_file(bucket_id)
        if not file_path:
            return False
        try:
            with cross_process_file_lock(file_path):
                post = self._load_post_safe(file_path)
                post["immutable"] = bool(on)
                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(frontmatter.dumps(post))
        except Exception as e:
            logger.error(f"Failed to set immutable / 设置不可变标记失败: {bucket_id}: {e}")
            return False
        logger.info(
            f"Set immutable={bool(on)} / 不可变标记: {bucket_id}"
            + (" [LOCKED]" if on else " [UNLOCKED]")
        )
        self._index_upsert_by_id(bucket_id)
        return True

    async def update(self, bucket_id: str, **kwargs) -> bool:
        """
        Update bucket content or metadata fields.
        更新桶的内容或元数据字段。
        """
        file_path = self._find_bucket_file(bucket_id)
        if not file_path:
            return False

        try:
            with cross_process_file_lock(file_path):
                post = self._load_post_safe(file_path)
                self._reject_if_immutable(post, bucket_id)

                # --- Pinned/protected buckets: lock importance to 10, ignore importance changes ---
                # --- 钉选/保护桶：importance 不可修改，强制保持 10 ---
                is_pinned = post.get("pinned", False) or post.get("protected", False)
                if is_pinned:
                    kwargs.pop("importance", None)  # silently ignore importance update

                # Phase 1: ensure schema_version and custom_scores on any update (helps migrate old files)
                # Phase 2: skip forcing custom_scores on child chunks (they intentionally omit it)
                if not post.get("schema_version"):
                    post["schema_version"] = "x-1.0"
                is_child_chunk = post.get("type") == "chunk" and post.get("chunk_index") is not None and int(post.get("chunk_index", -1)) > 0
                if is_child_chunk:
                    if "custom_scores" in post:
                        post.pop("custom_scores", None)
                else:
                    if "custom_scores" not in post or not isinstance(post.get("custom_scores"), dict):
                        post["custom_scores"] = self._ensure_custom_scores_defaults(None)

                # --- Update only fields that were passed in / 只改传入的字段 ---
                if "content" in kwargs:
                    post.content = kwargs["content"]  # wikilink injection disabled; LLM adds [[]] via prompt
                if "tags" in kwargs:
                    post["tags"] = kwargs["tags"]
                if "importance" in kwargs:
                    post["importance"] = max(1, min(10, int(kwargs["importance"])))
                if "domain" in kwargs:
                    post["domain"] = kwargs["domain"]
                if "valence" in kwargs:
                    post["valence"] = max(0.0, min(1.0, float(kwargs["valence"])))
                if "arousal" in kwargs:
                    post["arousal"] = max(0.0, min(1.0, float(kwargs["arousal"])))
                if "name" in kwargs:
                    post["name"] = sanitize_name(kwargs["name"])
                if "resolved" in kwargs:
                    post["resolved"] = bool(kwargs["resolved"])
                if "pinned" in kwargs:
                    post["pinned"] = bool(kwargs["pinned"])
                    if kwargs["pinned"]:
                        post["importance"] = 10  # pinned → lock importance to 10
                if "digested" in kwargs:
                    post["digested"] = bool(kwargs["digested"])
                if "model_valence" in kwargs:
                    post["model_valence"] = max(0.0, min(1.0, float(kwargs["model_valence"])))
                if "custom_scores" in kwargs:
                    existing_cs = dict(post.get("custom_scores", {}) or {})
                    merged = {**existing_cs, **(kwargs["custom_scores"] or {})}
                    post["custom_scores"] = self._ensure_custom_scores_defaults(merged)
                if "ref" in kwargs:
                    ref_val = str(kwargs["ref"] or "").strip().lower().removeprefix("ref:")
                    if ref_val:
                        post["ref"] = ref_val
                    elif "ref" in post:
                        del post["ref"]
                if "embedding_text" in kwargs:
                    et_val = kwargs["embedding_text"]
                    if et_val is None or str(et_val).strip() == "":
                        post.pop("embedding_text", None)
                    else:
                        post["embedding_text"] = str(et_val).strip()
                if "correction_notes" in kwargs:
                    notes_val = kwargs["correction_notes"]
                    if notes_val is None or str(notes_val).strip() == "":
                        post.pop("correction_notes", None)
                    else:
                        post["correction_notes"] = str(notes_val).strip()[:4000]
                if "project_id" in kwargs:
                    norm_pid = normalize_project_id(kwargs["project_id"])
                    if norm_pid:
                        post["project_id"] = norm_pid
                    elif "project_id" in post:
                        del post["project_id"]
                if "x_meta" in kwargs:
                    validated = validate_x_meta(kwargs["x_meta"])
                    if validated:
                        post["x_meta"] = validated
                    elif "x_meta" in post:
                        del post["x_meta"]

                # --- Auto-refresh activation time / 自动刷新激活时间 ---
                post["last_active"] = now_iso()

                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(frontmatter.dumps(post))

                # --- Relocate on domain change / 主题域变更时移动文件 ---
                if "domain" in kwargs:
                    domain = post.get("domain", ["未分类"])
                    btype = post.get("type", "dynamic")
                    if btype == "permanent":
                        self._move_bucket(file_path, self.permanent_dir, domain)
                    elif btype == "feel":
                        self._move_bucket(file_path, self.feel_dir, domain)
                    else:
                        self._move_bucket(file_path, self.dynamic_dir, domain)
                    file_path = self._find_bucket_file(bucket_id) or file_path

                # --- Auto-move: pinned → permanent/ ---
                # --- 自动移动：钉选 → permanent/ ---
                # NOTE: resolved buckets are NOT auto-archived here.
                # They stay in dynamic/ and decay naturally until score < threshold.
                # 注意：resolved 桶不在此自动归档，留在 dynamic/ 随衰减引擎自然归档。
                domain = post.get("domain", ["未分类"])
                if kwargs.get("pinned") and post.get("type") != "permanent":
                    post["type"] = "permanent"
                    with open(file_path, "w", encoding="utf-8") as f:
                        f.write(frontmatter.dumps(post))
                    self._move_bucket(file_path, self.permanent_dir, domain)
        except MemoryImmutableError:
            raise
        except Exception as e:
            logger.error(f"Failed to update bucket / 更新桶失败: {file_path}: {e}")
            return False

        logger.info(f"Updated bucket / 更新记忆桶: {bucket_id}")
        self._index_upsert_by_id(bucket_id)
        try:
            from audit_hooks import after_bucket_write
            await after_bucket_write(self, bucket_id, "update")
        except Exception:
            pass
        return True

    # ---------------------------------------------------------
    # Phase 5: Append-only relations helper (for sleep clustering)
    # 追加关系（睡眠模式专用，幂等、不触碰激活时间）
    # ---------------------------------------------------------
    async def append_relations(self, bucket_id: str, new_relation_ids: list[str]) -> bool:
        """
        Append new bucket IDs to this bucket's relations list (idempotent, deduped, no self-refs).
        Pure metadata write — does NOT touch last_active / activation_count.
        Used exclusively by sleep() to record cross-cluster high-similarity connections.
        追加新关联 ID 到 relations 字段（幂等、去重、不自指）。不更新激活时间。
        仅供 sleep 模块写入“意外但相关”的新连接。
        """
        if not bucket_id or not new_relation_ids:
            return True  # nothing to do is success

        file_path = self._find_bucket_file(bucket_id)
        if not file_path:
            return False

        try:
            with cross_process_file_lock(file_path):
                post = self._load_post_safe(file_path)
                existing = post.get("relations", []) or []
                if not isinstance(existing, list):
                    existing = []

                changed = False
                for rid in new_relation_ids:
                    rid = str(rid).strip() if rid else ""
                    if rid and rid != bucket_id and rid not in existing:
                        existing.append(rid)
                        changed = True

                if not changed:
                    return True  # already present — idempotent no-op

                post["relations"] = existing

                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(frontmatter.dumps(post))

            logger.info(f"Appended relations to {bucket_id}: {new_relation_ids}")
            return True
        except Exception as e:
            logger.warning(f"Failed to append relations to {bucket_id}: {e}")
            return False

    # ---------------------------------------------------------
    # Delete bucket
    # 删除桶
    # ---------------------------------------------------------
    async def delete(self, bucket_id: str) -> bool:
        """
        Delete a memory bucket file.
        删除指定的记忆桶文件。
        """
        file_path = self._find_bucket_file(bucket_id)
        if not file_path:
            return False

        try:
            post = self._load_post_safe(file_path)
            self._reject_if_immutable(post, bucket_id)
            os.remove(file_path)
        except MemoryImmutableError:
            raise
        except OSError as e:
            logger.error(f"Failed to delete bucket file / 删除桶文件失败: {file_path}: {e}")
            return False

        logger.info(f"Deleted bucket / 删除记忆桶: {bucket_id}")
        self._index_delete(bucket_id)
        try:
            from audit_hooks import after_bucket_delete
            await after_bucket_delete(bucket_id)
        except Exception:
            pass
        return True

    # ---------------------------------------------------------
    # Touch bucket (refresh activation time + increment count)
    # 触碰桶（刷新激活时间 + 累加激活次数）
    # Called on every recall hit; affects decay score.
    # 每次检索命中时调用，影响衰减得分。
    # ---------------------------------------------------------
    async def touch(self, bucket_id: str, active_tick: int | None = None) -> None:
        """
        Update a bucket's last activation time and count.
        Also triggers time ember: nearby memories get a slight activation boost.
        更新桶的最后激活时间和激活次数。
        同时触发时间涟漪：时间上相邻的记忆轻微唤醒。
        """
        file_path = self._find_bucket_file(bucket_id)
        if not file_path:
            return

        try:
            post = self._load_post_safe(file_path)
            post["last_active"] = now_iso()
            post["activation_count"] = post.get("activation_count", 0) + 1
            if active_tick is not None:
                post["last_active_tick"] = int(active_tick)

            from utils import atomic_text_write

            atomic_text_write(file_path, frontmatter.dumps(post))

            # --- Time ember: boost nearby memories within ±48h ---
            # --- 时间涟漪：±48小时内的记忆轻微唤醒 ---
            current_time = datetime.fromisoformat(str(post.get("created", post.get("last_active", ""))))
            await self._time_ember(bucket_id, current_time)
            self._index_upsert_by_id(bucket_id)
        except Exception as e:
            logger.warning(f"Failed to touch bucket / 触碰桶失败: {bucket_id}: {e}")

    async def _time_ember(self, source_id: str, reference_time: datetime, hours: float = 48.0) -> None:
        """
        Slightly boost activation_count of buckets created/activated near the reference time.
        轻微提升时间相邻桶的激活次数（+0.3），不改 last_active 避免递归唤醒。
        Max 5 buckets emberd per touch to bound I/O.
        """
        try:
            all_buckets = await self.list_all(include_archive=False)
        except Exception:
            return

        emberd = 0
        max_ember = 5
        for bucket in all_buckets:
            if emberd >= max_ember:
                break
            if bucket["id"] == source_id:
                continue
            meta = bucket.get("metadata", {})
            # Skip pinned/permanent/feel
            if meta.get("pinned") or meta.get("protected") or meta.get("type") in ("permanent", "feel"):
                continue

            created_str = meta.get("created", meta.get("last_active", ""))
            try:
                created = datetime.fromisoformat(str(created_str))
                delta_hours = abs((reference_time - created).total_seconds()) / 3600
            except (ValueError, TypeError):
                continue

            if delta_hours <= hours:
                # Boost activation_count by 0.3 (fractional), don't change last_active
                file_path = self._find_bucket_file(bucket["id"])
                if not file_path:
                    continue
                try:
                    post = self._load_post_safe(file_path)
                    current_count = post.get("activation_count", 1)
                    # Store as float for fractional increments; calculate_score handles it
                    post["activation_count"] = round(current_count + 0.3, 1)
                    with open(file_path, "w", encoding="utf-8") as f:
                        f.write(frontmatter.dumps(post))
                    self._index_upsert_by_id(bucket["id"])
                    emberd += 1
                except Exception:
                    continue

    # ---------------------------------------------------------
    # Multi-dimensional search (core feature)
    # 多维搜索（核心功能）
    #
    # Strategy: domain pre-filter → weighted multi-dim ranking
    # 策略：主题域预筛 → 多维加权精排
    #
    # Ranking formula:
    #   total = topic(×w_topic) + emotion(×w_emotion)
    #           + time(×w_time) + importance(×w_importance)
    #
    # Per-dimension scores (normalized to 0~1):
    #   topic     = rapidfuzz weighted match (name/tags/domain/body)
    #   emotion   = 1 - Euclidean distance (query v/a vs bucket v/a)
    #   time      = e^(-0.02 × days) (recent memories first)
    #   importance = importance / 10
    # ---------------------------------------------------------
    def _collect_list_entries_by_project(
        self, project_id: str, *, include_archive: bool = False
    ) -> list[dict]:
        """Load light bucket entries for one project; prefer T6 index (no full vault scan)."""
        norm_pid = normalize_project_id(project_id)
        if not norm_pid:
            return self._collect_list_entries(include_archive=include_archive)

        all_file_paths = self._iter_bucket_file_paths(include_archive=True)
        if self.meta_index and not self.meta_index.is_stale(
            all_file_paths, include_archive=True
        ):
            entries = self.meta_index.list_entries_by_project_id(
                norm_pid, include_archive=include_archive
            )
            logger.debug(
                "list_by_project: %d entries from bucket_meta index "
                "(project_id=%s, archive=%s)",
                len(entries),
                norm_pid,
                include_archive,
            )
            return entries

        entries = self._collect_list_entries(include_archive=include_archive)
        return [
            e
            for e in entries
            if normalize_project_id((e.get("metadata") or {}).get("project_id"))
            == norm_pid
        ]

    async def search(
        self,
        query: str,
        limit: int = None,
        domain_filter: list[str] = None,
        query_valence: float = None,
        query_arousal: float = None,
        project_id: str = "",
    ) -> list[dict]:
        """
        Multi-dimensional indexed search for memory buckets.
        多维索引搜索记忆桶。

        domain_filter: pre-filter by domain (None = search all)
        query_valence/arousal: emotion coordinates for resonance scoring
        """
        norm_pid = normalize_project_id(project_id)
        if not query or not query.strip():
            return []

        limit = limit or self.max_results
        if norm_pid:
            all_buckets = self._collect_list_entries_by_project(
                norm_pid, include_archive=False
            )
        else:
            all_buckets = await self.list_all(include_archive=False)
        if not all_buckets:
            return []

        project_ids: set[str] | None = (
            {b["id"] for b in all_buckets} if norm_pid else None
        )

        # --- Layer 1: domain pre-filter (fast scope reduction) ---
        # --- 第一层：主题域预筛（快速缩小范围）---
        if domain_filter:
            filter_set = {d.lower() for d in domain_filter}
            candidates = [
                b for b in all_buckets
                if {d.lower() for d in b["metadata"].get("domain", [])} & filter_set
            ]
            # Fall back to full search if pre-filter yields nothing
            # 预筛为空则回退全量搜索
            if not candidates:
                candidates = all_buckets
        else:
            candidates = all_buckets

        # --- Layer 1.5: embedding pre-filter (optional, reduces multi-dim ranking set) ---
        # --- 第1.5层：embedding 预筛（可选，缩小精排候选集）---
        if self.embedding_engine and self.embedding_engine.enabled:
            try:
                vector_results = await self.embedding_engine.search_similar(query, top_k=50)
                if vector_results:
                    vector_ids = {bid for bid, _ in vector_results}
                    if project_ids is not None:
                        vector_ids &= project_ids
                    emb_candidates = [b for b in candidates if b["id"] in vector_ids]
                    if emb_candidates:  # only replace if there's non-empty overlap
                        candidates = emb_candidates
                    # else: keep original candidates as fallback
            except Exception as e:
                logger.warning(f"Embedding pre-filter failed, using fuzzy only / embedding 预筛失败: {e}")

        candidates = self._hydrate_buckets_content(candidates)

        # --- Layer 2: weighted multi-dim ranking ---
        # --- 第二层：多维加权精排 ---
        scored = []
        for bucket in candidates:
            meta = bucket.get("metadata", {})

            try:
                # Dim 1: topic relevance (fuzzy text, 0~1)
                topic_score = self._calc_topic_score(query, bucket)

                # Dim 2: emotion resonance (coordinate distance, 0~1)
                emotion_score = self._calc_emotion_score(
                    query_valence, query_arousal, meta
                )

                # Dim 3: time proximity (exponential decay, 0~1)
                time_score = self._calc_time_score(meta)

                # Dim 4: importance (direct normalization)
                importance_score = max(1, min(10, int(meta.get("importance", 5)))) / 10.0

                # --- Weighted sum / 加权求和 ---
                total = (
                    topic_score * self.w_topic
                    + emotion_score * self.w_emotion
                    + time_score * self.w_time
                    + importance_score * self.w_importance
                )
                # Normalize to 0~100 for readability
                weight_sum = self.w_topic + self.w_emotion + self.w_time + self.w_importance
                normalized = (total / weight_sum) * 100 if weight_sum > 0 else 0

                # Phase 1: add custom tag scores boost (weight = base + interest*w1 + ...)
                custom_boost = self._calc_custom_tag_boost(meta)
                final_score = min(100.0, normalized + custom_boost)

                # Threshold check uses raw (pre-penalty) score so resolved buckets
                # 阈值用原始分数判定，确保 resolved 桶在关键词命中时仍可被搜出
                # remain reachable by keyword (penalty applied only to ranking).
                if final_score >= self.fuzzy_threshold:
                    # Resolved buckets get ranking penalty (but still reachable by keyword)
                    # 已解决的桶仅在排序时降权
                    if meta.get("resolved", False):
                        final_score *= 0.3
                    bucket["score"] = round(final_score, 2)
                    scored.append(bucket)
            except Exception as e:
                logger.warning(
                    f"Scoring failed for bucket {bucket.get('id', '?')} / "
                    f"桶评分失败: {e}"
                )
                continue

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:limit]

    # ---------------------------------------------------------
    # Tag/domain/name coarse gate (first pass only — not used for ranking)
    # 标签粗筛：过滤 metadata 完全对不上 query 的长尾；无标签或高余弦直通
    # ---------------------------------------------------------
    @staticmethod
    def _passes_tag_coarse_gate(query: str, meta: dict, fuzz_thresh: int) -> bool:
        if not isinstance(meta, dict):
            return True
        if meta.get("pinned") or meta.get("protected"):
            return True
        if int(meta.get("importance", 5)) >= 8:
            return True

        tags = meta.get("tags") or []
        if not tags:
            return True

        q = (query or "").strip()
        if not q:
            return True

        name = str(meta.get("name") or "")
        if fuzz.partial_ratio(q, name) >= fuzz_thresh:
            return True
        for d in (meta.get("domain") or []):
            if fuzz.partial_ratio(q, str(d)) >= fuzz_thresh:
                return True
        for tag in tags:
            if fuzz.partial_ratio(q, str(tag)) >= fuzz_thresh:
                return True

        segments = [
            s for s in re.findall(r"[\u4e00-\u9fff]{2,}|[a-zA-Z]{3,}", q)
            if len(s) >= 2
        ]
        for tag in tags:
            ts = str(tag)
            for seg in segments:
                if seg in ts or ts in q:
                    return True
        return False

    # ---------------------------------------------------------
    # Vector-primary surfacing search: cosine ranking + tag coarse gate
    # 向量为主检索：高余弦门槛排序，标签仅作长尾粗筛
    # ---------------------------------------------------------
    async def vector_primary_search(
        self,
        query: str,
        limit: int = None,
        min_cosine: float | None = None,
        tag_coarse_fuzz: int | None = None,
        cosine_bypass: float | None = None,
        recency_weight: float | None = None,
        domain_filter: list[str] | None = None,
        use_tag_gate: bool = True,
        project_id: str = "",
    ) -> list[dict]:
        if not query or not str(query).strip():
            return []
        if not self.embedding_engine or not getattr(self.embedding_engine, "enabled", False):
            logger.warning("vector_primary_search: embedding disabled, falling back to hybrid")
            return await self.hybrid_search(
                query, limit=limit, domain_filter=domain_filter, project_id=project_id,
            )

        limit = limit or self.max_results
        min_cos = float(min_cosine if min_cosine is not None else 0.8)
        tag_fuzz = int(tag_coarse_fuzz if tag_coarse_fuzz is not None else 28)
        bypass = float(cosine_bypass if cosine_bypass is not None else 0.70)
        rec_w = float(recency_weight if recency_weight is not None else 0.08)

        norm_pid = normalize_project_id(project_id)
        if norm_pid:
            all_buckets = self._collect_list_entries_by_project(
                norm_pid, include_archive=False
            )
        else:
            all_buckets = await self.list_all(include_archive=False)
        bucket_map = {b["id"]: b for b in all_buckets}
        project_ids = set(bucket_map.keys()) if norm_pid else None

        vec_hits = await self.embedding_engine.search_similar(
            query,
            top_k=max(80, limit * 10),
            min_cosine=min_cos,
        )
        if not vec_hits:
            return []

        domain_set = {d.lower() for d in domain_filter} if domain_filter else None

        results: list[dict] = []
        for bid, cosine in vec_hits:
            if project_ids is not None and bid not in project_ids:
                continue
            bucket = bucket_map.get(bid)
            if not bucket:
                continue
            meta = bucket.get("metadata", {})
            if meta.get("type") == "feel":
                continue
            if domain_set:
                bdoms = {str(x).lower() for x in (meta.get("domain") or [])}
                if bdoms and not (bdoms & domain_set):
                    continue
            if use_tag_gate and cosine < bypass and not self._passes_tag_coarse_gate(query, meta, tag_fuzz):
                continue

            days = _safe_days_since(meta)
            rec = recency_multiplier(days, gamma=0.1)
            rec_boost = 1.0 + (rec - 1.0) * max(0.0, min(0.3, rec_w))
            score = cosine * rec_boost

            bb = dict(bucket)
            bb["retrieval_score"] = round(score, 4)
            bb["cosine_score"] = round(cosine, 4)
            bb["score"] = round(score * 100, 2)
            bb["vector_match"] = True
            results.append(bb)

        results.sort(key=lambda x: x.get("retrieval_score", 0.0), reverse=True)
        if norm_pid:
            results = self._hydrate_buckets_content(results)
        return results[:limit]

    async def search_for_surfacing(
        self,
        query: str,
        limit: int = None,
        domain_filter: list[str] | None = None,
        config: dict | None = None,
        project_id: str = "",
    ) -> list[dict]:
        """Unified path-B: v2 chain/topic index first, then ref/vector fallback."""
        cfg = config or {}
        surf = cfg.get("surfacing", {}) or {}
        limit = limit or int(surf.get("max_per_message", 3))
        norm_pid = normalize_project_id(project_id)

        if norm_pid:
            from ref_resolver import surfacing_search_with_refs
            return await surfacing_search_with_refs(
                self,
                query,
                limit=max(limit, 8),
                config=cfg,
                domain_filter=domain_filter,
                project_id=norm_pid,
            )

        chains_cfg = cfg.get("chains", {}) or {}
        if chains_cfg.get("enabled", True):
            from chain_surfacing import ChainSurfacing
            cs = ChainSurfacing(cfg)
            hits = await cs.surfacing_search(self, query, limit=max(limit, 8), config=cfg)
            if hits:
                return hits

        from ref_resolver import surfacing_search_with_refs
        return await surfacing_search_with_refs(
            self, query, limit=max(limit, 8), config=cfg, domain_filter=domain_filter,
        )

    # ---------------------------------------------------------
    # Phase 7: Hybrid retrieval (BM25 + cosine fusion + recency activation factor)
    # 混合检索：BM25（关键词）+ 余弦（语义）加权融合 + 时间激活加成（近期 last_active 优先）
    # 取代 breath 里原来“两通道直接 append 去重”的合并策略。
    # 调用方（breath）负责 context 拼接 query 后再传；这里只做纯评分融合+排序。
    # 返回的 bucket dict 新增 "retrieval_score" 字段（已融合+recency）。
    # 向后兼容：老 search() 仍保留原多维 fuzzy 逻辑（供其他调用方）。
    # ---------------------------------------------------------
    async def hybrid_search(
        self,
        query: str,
        limit: int = None,
        domain_filter: list[str] = None,
        query_valence: float = None,
        query_arousal: float = None,
        alpha: float | None = None,
        gamma: float | None = None,
        project_id: str = "",
    ) -> list[dict]:
        """
        Phase 7 optimized retrieval path.
        Returns buckets sorted by fused retrieval_score (desc).
        """
        if not query or not str(query).strip():
            return []

        limit = limit or self.max_results
        alpha = alpha if alpha is not None else float(self.retrieval_cfg.get("bm25_weight", 0.3))
        gamma = gamma if gamma is not None else float(self.retrieval_cfg.get("recency_gamma", 0.1))

        norm_pid = normalize_project_id(project_id)
        if norm_pid:
            all_buckets = self._collect_list_entries_by_project(
                norm_pid, include_archive=False
            )
        else:
            all_buckets = await self.list_all(include_archive=False)
        if not all_buckets:
            return []

        project_ids: set[str] | None = (
            {b["id"] for b in all_buckets} if norm_pid else None
        )

        # domain pre-filter (reuse logic)
        if domain_filter:
            fset = {d.lower() for d in domain_filter}
            candidates = [
                b for b in all_buckets
                if {str(x).lower() for x in (b.get("metadata", {}).get("domain") or [])} & fset
            ] or all_buckets
        else:
            candidates = all_buckets

        # optional embedding pre-filter to shrink candidate set (performance)
        if self.embedding_engine and getattr(self.embedding_engine, "enabled", False):
            try:
                vec_hits = await self.embedding_engine.search_similar(query, top_k=80)
                if vec_hits:
                    vids = {bid for bid, _ in vec_hits}
                    if project_ids is not None:
                        vids &= project_ids
                    emb_cand = [b for b in candidates if b.get("id") in vids]
                    if emb_cand:
                        candidates = emb_cand
            except Exception as e:
                logger.warning(f"[Phase7] embedding pre-filter in hybrid failed: {e}")

        # Load bodies only for pre-filtered candidates (index supplied metadata).
        candidates = self._hydrate_buckets_content(candidates)

        # cosine map for all candidates (or subset)
        cosine_map: dict[str, float] = {}
        if self.embedding_engine and getattr(self.embedding_engine, "enabled", False):
            try:
                # fetch more than candidates to be safe
                vecs = await self.embedding_engine.search_similar(query, top_k=max(100, len(candidates)))
                cosine_map = {bid: float(sim) for bid, sim in (vecs or [])}
                if project_ids is not None:
                    cosine_map = {
                        bid: sim for bid, sim in cosine_map.items() if bid in project_ids
                    }
            except Exception as e:
                logger.warning(f"[Phase7] cosine fetch failed in hybrid: {e}")

        # core Phase 7 fusion + recency (pure, from utils)
        retrieval_scores = compute_retrieval_scores(
            query=query,
            buckets=candidates,
            cosine_map=cosine_map,
            alpha=alpha,
            gamma=gamma,
        )

        # attach + filter (use a reasonable floor so weak matches don't pollute)
        results: list[dict] = []
        floor = 0.01  # very low; almost everything with any signal passes
        for b in candidates:
            bid = b.get("id", "")
            rscore = retrieval_scores.get(bid, 0.0)
            if rscore >= floor:
                bb = dict(b)  # shallow copy to not mutate original list
                bb["retrieval_score"] = round(rscore, 4)
                # also keep legacy "score" for UI/compat (map to retrieval)
                bb["score"] = round(rscore * 100, 2)  # scale for readability like old
                results.append(bb)

        results.sort(key=lambda x: x.get("retrieval_score", 0.0), reverse=True)
        return results[:limit]

    # ---------------------------------------------------------
    # Topic relevance sub-score:
    # name(×3) + domain(×2.5) + tags(×2) + body(×1)
    # 文本相关性子分：桶名(×3) + 主题域(×2.5) + 标签(×2) + 正文(×1)
    # ---------------------------------------------------------
    def _calc_topic_score(self, query: str, bucket: dict) -> float:
        """
        Calculate text dimension relevance score (0~1).
        计算文本维度的相关性得分。
        """
        meta = bucket.get("metadata", {})

        name_score = fuzz.partial_ratio(query, meta.get("name", "")) * 3
        domain_score = (
            max(
                (fuzz.partial_ratio(query, d) for d in meta.get("domain", [])),
                default=0,
            )
            * 2.5
        )
        tag_score = (
            max(
                (fuzz.partial_ratio(query, tag) for tag in meta.get("tags", [])),
                default=0,
            )
            * 2
        )
        content_score = fuzz.partial_ratio(query, bucket.get("content", "")[:1000]) * self.content_weight

        return (name_score + domain_score + tag_score + content_score) / (100 * (3 + 2.5 + 2 + self.content_weight))

    # ---------------------------------------------------------
    # Emotion resonance sub-score:
    # Based on Russell circumplex Euclidean distance
    # 情感共鸣子分：基于环形情感模型的欧氏距离
    # No emotion in query → neutral 0.5 (doesn't affect ranking)
    # ---------------------------------------------------------
    def _calc_emotion_score(
        self, q_valence: float, q_arousal: float, meta: dict
    ) -> float:
        """
        Calculate emotion resonance score (0~1, closer = higher).
        计算情感共鸣度（0~1，越近越高）。
        """
        if q_valence is None or q_arousal is None:
            return 0.5  # No emotion coordinates → neutral / 无情感坐标时给中性分

        try:
            b_valence = float(meta.get("valence", 0.5))
            b_arousal = float(meta.get("arousal", 0.3))
        except (ValueError, TypeError):
            return 0.5

        # Euclidean distance, max sqrt(2) ≈ 1.414
        dist = math.sqrt((q_valence - b_valence) ** 2 + (q_arousal - b_arousal) ** 2)
        return max(0.0, 1.0 - dist / 1.414)

    # ---------------------------------------------------------
    # Time proximity sub-score:
    # More recent activation → higher score
    # 时间亲近子分：距上次激活越近分越高
    # ---------------------------------------------------------
    def _calc_time_score(self, meta: dict) -> float:
        """
        Calculate time proximity score (0~1, more recent = higher).
        计算时间亲近度。
        """
        last_active_str = meta.get("last_active", meta.get("created", ""))
        try:
            last_active = datetime.fromisoformat(str(last_active_str))
            days = max(0.0, (datetime.now() - last_active).total_seconds() / 86400)
        except (ValueError, TypeError):
            days = 30
        return math.exp(-0.02 * days)

    # ---------------------------------------------------------
    # Phase 1: Custom tag scores boost (read all params from config weight_formula)
    # 维度评分加成：boost = custom_tag_base + Σ(五维 * w)；domain 非空额外加成
    # ---------------------------------------------------------
    def _calc_custom_tag_boost(self, meta: dict) -> float:
        cs = self._ensure_custom_scores_defaults(meta.get("custom_scores"))
        boost = float(self.custom_tag_base)

        for k in self.SCORE_DIMENSIONS:
            val = float(cs.get(k, 0.5))
            w = float(self.custom_tag_weights.get(k, 0.0))
            boost += val * w

        domain = meta.get("domain", [])
        if isinstance(domain, list) and len([x for x in domain if str(x).strip()]) > 0:
            boost += float(self.domain_tag_bonus)

        # source_type multiplier (light touch on the boost itself)
        st = str(cs.get("source_type", "legacy"))
        mult = float(self.source_type_weights.get(st, 1.0))
        boost *= mult

        return round(max(0.0, boost), 2)

    # ---------------------------------------------------------
    # List all buckets
    # 列出所有桶
    # ---------------------------------------------------------
    async def list_all(
        self, include_archive: bool = False, *, include_content: bool = False
    ) -> list[dict]:
        """
        List all buckets using the SQLite metadata index when fresh.

        Returns light entries (empty ``content``) by default so decay, surfacing,
        and search pre-filters avoid reading every ``.md`` body. Pass
        ``include_content=True`` when callers need full text (e.g. dedup).
        """
        entries = self._collect_list_entries(include_archive=include_archive)
        if include_content:
            return self._hydrate_buckets_content(entries)
        return entries

    # ---------------------------------------------------------
    # Cursor-based paginated listing (light metadata scan + full load for page)
    # 游标分页：先扫 frontmatter 排序/过滤，仅对当页条目读全文
    # ---------------------------------------------------------
    @staticmethod
    def _encode_pagination_cursor(sort_key: str | float, bucket_id: str) -> str:
        payload = {"k": sort_key, "i": bucket_id}
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    @staticmethod
    def _decode_pagination_cursor(cursor: str) -> tuple[str | float, str] | None:
        if not cursor or not isinstance(cursor, str):
            return None
        pad = "=" * (-len(cursor) % 4)
        try:
            raw = base64.urlsafe_b64decode(cursor + pad)
            payload = json.loads(raw.decode("utf-8"))
            return payload["k"], str(payload["i"])
        except Exception:
            # Legacy ``score:id`` cursors (score is numeric only)
            parts = cursor.rsplit(":", 1)
            if len(parts) != 2:
                return None
            try:
                return float(parts[0]), parts[1]
            except ValueError:
                return None

    @staticmethod
    def _pagination_sort_key(entry: dict, *, by_score: bool) -> tuple:
        if by_score:
            return (-float(entry.get("_sort_score", 0.0)), str(entry.get("id", "")))
        return (str(entry.get("_sort_score", "")), str(entry.get("id", "")))

    @staticmethod
    def _entry_after_cursor(
        entry: dict,
        cursor_key: str | float,
        cursor_id: str,
        *,
        by_score: bool,
    ) -> bool:
        key = entry.get("_sort_score", 0.0 if by_score else "")
        bid = str(entry.get("id", ""))
        if by_score:
            score = float(key)
            cscore = float(cursor_key)
            if score < cscore:
                return True
            if score == cscore and bid > cursor_id:
                return True
            return False
        created = str(key)
        ccreated = str(cursor_key)
        if created < ccreated:
            return True
        if created == ccreated and bid > cursor_id:
            return True
        return False

    def _iter_bucket_file_paths(self, include_archive: bool = False) -> list[str]:
        paths: list[str] = []
        dirs = [self.permanent_dir, self.dynamic_dir, self.feel_dir, self.knowledge_dir]
        if include_archive:
            dirs.append(self.archive_dir)
        for dir_path in dirs:
            if not os.path.exists(dir_path):
                continue
            for root, _, files in os.walk(dir_path):
                for filename in files:
                    if filename.endswith(".md"):
                        paths.append(os.path.join(root, filename))
        return paths

    def _load_bucket_light(self, file_path: str) -> Optional[dict]:
        """Load bucket metadata only (defer body read until page projection)."""
        try:
            post = self._load_post_safe(file_path)
            meta = dict(post.metadata)
            is_child = (
                meta.get("type") == "chunk"
                and int(meta.get("chunk_index", 0) or 0) > 0
            )
            if not is_child:
                meta["custom_scores"] = self._ensure_custom_scores_defaults(
                    meta.get("custom_scores"),
                )
            return {
                "id": post.get("id", Path(file_path).stem),
                "metadata": meta,
                "content": "",
                "path": file_path,
            }
        except Exception as e:
            logger.warning(
                f"Failed to light-load bucket file / 轻量加载桶文件失败: {file_path}: {e}"
            )
            return None

    def _ensure_bucket_content(self, bucket: dict) -> dict:
        if bucket.get("content"):
            return bucket
        file_path = bucket.get("path")
        if not file_path:
            return bucket
        full = self._load_bucket(file_path)
        return full if full else bucket

    def _hydrate_buckets_content(self, buckets: list[dict]) -> list[dict]:
        """Load ``.md`` bodies for light index entries that lack ``content``."""
        hydrated: list[dict] = []
        for bucket in buckets:
            if bucket.get("content"):
                hydrated.append(bucket)
                continue
            file_path = bucket.get("path")
            if not file_path:
                hydrated.append(bucket)
                continue
            full = self._load_bucket(file_path)
            hydrated.append(full if full else bucket)
        return hydrated

    def _index_upsert_file(self, file_path: str) -> None:
        if not self.meta_index:
            return
        bucket = self._load_bucket_light(file_path)
        if not bucket:
            return
        try:
            self.meta_index.upsert_bucket(
                bucket,
                ensure_custom_scores=self._ensure_custom_scores_defaults,
            )
        except Exception as e:
            logger.warning("bucket_meta index upsert failed for %s: %s", file_path, e)

    def _index_upsert_by_id(self, bucket_id: str) -> None:
        if not self.meta_index:
            return
        file_path = self._find_bucket_file(bucket_id)
        if file_path:
            self._index_upsert_file(file_path)
        else:
            self._index_delete(bucket_id)

    def _index_delete(self, bucket_id: str) -> None:
        if not self.meta_index or not bucket_id:
            return
        try:
            self.meta_index.delete(bucket_id)
        except Exception as e:
            logger.warning("bucket_meta index delete failed for %s: %s", bucket_id, e)

    def _collect_list_entries(self, include_archive: bool = False) -> list[dict]:
        """Load light bucket entries; prefer SQLite index when fresh."""
        all_file_paths = self._iter_bucket_file_paths(include_archive=True)
        if self.meta_index and not self.meta_index.is_stale(
            all_file_paths, include_archive=True
        ):
            entries = self.meta_index.list_entries(include_archive=include_archive)
            logger.debug(
                "list_all: %d entries from bucket_meta index (archive=%s)",
                len(entries),
                include_archive,
            )
            return entries

        scan_paths = (
            all_file_paths
            if self.meta_index
            else self._iter_bucket_file_paths(include_archive=include_archive)
        )
        entries: list[dict] = []
        seen_ids: set[str] = set()
        for file_path in scan_paths:
            bucket = self._load_bucket_light(file_path)
            if not bucket:
                continue
            bid = bucket["id"]
            if bid in seen_ids:
                continue
            seen_ids.add(bid)
            entries.append(bucket)

        if self.meta_index and entries:
            try:
                self.meta_index.rebuild(entries)
                logger.info("bucket_meta index rebuilt: %d rows", len(entries))
            except Exception as e:
                logger.warning("bucket_meta index rebuild failed: %s", e)

        if self.meta_index and not include_archive:
            return [
                e
                for e in entries
                if e.get("path")
                and not self.meta_index._is_archived_path(str(e["path"]))
            ]
        return entries

    async def rebuild_meta_index(self, include_archive: bool = True) -> dict:
        """Full rescan of vault frontmatter into bucket_meta SQLite index."""
        file_paths = self._iter_bucket_file_paths(include_archive=include_archive)
        entries: list[dict] = []
        seen_ids: set[str] = set()
        for file_path in file_paths:
            bucket = self._load_bucket_light(file_path)
            if not bucket:
                continue
            bid = bucket["id"]
            if bid in seen_ids:
                continue
            seen_ids.add(bid)
            entries.append(bucket)

        if not self.meta_index:
            return {"rebuilt": 0, "enabled": False}
        count = self.meta_index.rebuild(entries)
        return {"rebuilt": count, "enabled": True}

    async def list_paginated(
        self,
        limit: int = 50,
        cursor: str | None = None,
        include_archive: bool = False,
        domain_filter: list[str] | None = None,
        interest_min: float | None = None,
        bucket_type: str | None = None,
        extra_buckets: list[dict] | None = None,
        score_fn: Callable[[dict], float] | None = None,
        project_id: str = "",
    ) -> dict:
        """
        Cursor-paginated bucket listing.

        Filters apply before pagination. Default sort: ``score_fn`` descending when
        provided, otherwise ``created`` descending. Cursor encodes last item's sort
        key so the next page continues without offset drift.

        Returns ``{items, next_cursor, has_more, total}``.
        """
        limit = max(1, int(limit))
        domain_set = {d.lower() for d in domain_filter} if domain_filter else None
        type_filter = str(bucket_type).strip().lower() if bucket_type else None

        entries: list[dict] = []
        seen_ids: set[str] = set()

        norm_pid = normalize_project_id(project_id)
        if norm_pid:
            source_entries = self._collect_list_entries_by_project(
                norm_pid, include_archive=include_archive
            )
        else:
            source_entries = self._collect_list_entries(include_archive=include_archive)

        for bucket in source_entries:
            bid = bucket["id"]
            if bid in seen_ids:
                continue
            seen_ids.add(bid)
            entries.append(bucket)

        for bucket in extra_buckets or []:
            bid = bucket.get("id")
            if not bid or bid in seen_ids:
                continue
            seen_ids.add(bid)
            entries.append({
                "id": bid,
                "metadata": dict(bucket.get("metadata") or {}),
                "content": bucket.get("content") or "",
                "path": bucket.get("path"),
            })

        filtered: list[dict] = []
        for bucket in entries:
            meta = bucket.get("metadata", {})
            if domain_set:
                doms = {str(d).lower() for d in (meta.get("domain") or [])}
                if not doms or not (doms & domain_set):
                    continue
            if type_filter:
                btype = str(meta.get("type", "dynamic")).lower()
                if btype != type_filter:
                    continue
            if interest_min is not None:
                interest = float((meta.get("custom_scores") or {}).get("interest", 0.0))
                if interest < float(interest_min):
                    continue
            if score_fn is not None:
                try:
                    bucket["_sort_score"] = float(score_fn(meta))
                except Exception:
                    bucket["_sort_score"] = 0.0
            else:
                created = meta.get("created") or meta.get("last_active") or ""
                bucket["_sort_score"] = created
            filtered.append(bucket)

        if score_fn is not None:
            filtered.sort(key=lambda b: self._pagination_sort_key(b, by_score=True))
        else:
            filtered.sort(
                key=lambda b: self._pagination_sort_key(b, by_score=False),
                reverse=True,
            )

        total = len(filtered)
        start_idx = 0
        by_score = score_fn is not None
        cursor_pair = self._decode_pagination_cursor(cursor) if cursor else None
        if cursor_pair:
            cursor_key, cursor_id = cursor_pair
            for i, entry in enumerate(filtered):
                entry_key = entry.get("_sort_score", 0.0 if by_score else "")
                if entry["id"] == cursor_id and entry_key == cursor_key:
                    start_idx = i + 1
                    break
            else:
                for i, entry in enumerate(filtered):
                    if self._entry_after_cursor(
                        entry, cursor_key, cursor_id, by_score=by_score
                    ):
                        start_idx = i
                        break
                else:
                    start_idx = total

        page_slice = filtered[start_idx : start_idx + limit + 1]
        has_more = len(page_slice) > limit
        page_entries = page_slice[:limit]

        items: list[dict] = []
        for entry in page_entries:
            bucket = self._ensure_bucket_content(entry)
            bucket.pop("_sort_score", None)
            items.append(bucket)

        next_cursor = None
        if has_more and page_entries:
            last = page_entries[-1]
            next_cursor = self._encode_pagination_cursor(
                last.get("_sort_score", 0.0 if by_score else ""),
                last["id"],
            )

        return {
            "items": items,
            "next_cursor": next_cursor,
            "has_more": has_more,
            "total": total,
        }

    # ---------------------------------------------------------
    # Phase 2: Chunk hierarchy helpers for breath(include_adjacent_chunks)
    # ---------------------------------------------------------
    async def list_chunks_for_parent(self, parent_id: str) -> list[dict]:
        """Return all chunk-type buckets sharing the same parent_id, sorted by chunk_index ascending."""
        if not parent_id:
            return []
        all_buckets = await self.list_all(include_archive=False)
        chunks = []
        for b in all_buckets:
            m = b.get("metadata", {})
            if m.get("type") == "chunk" and m.get("parent_id") == parent_id:
                chunks.append(b)
        chunks.sort(key=lambda x: int(x.get("metadata", {}).get("chunk_index", 999)))
        return chunks

    async def get_adjacent_chunks(self, parent_id: str, center_index: int, window: int = 1) -> list[dict]:
        """Return sibling chunks with |chunk_index - center| <= window and != center, sorted."""
        if window < 1:
            window = 1
        all_sibs = await self.list_chunks_for_parent(parent_id)
        adjs = []
        for b in all_sibs:
            idx = int(b.get("metadata", {}).get("chunk_index", -999))
            if idx != center_index and abs(idx - center_index) <= window:
                adjs.append(b)
        adjs.sort(key=lambda x: int(x.get("metadata", {}).get("chunk_index", 0)))
        return adjs

    # ---------------------------------------------------------
    # Statistics (counts per category + total size)
    # 统计信息（各分类桶数量 + 总体积）
    # ---------------------------------------------------------
    async def get_stats(self) -> dict:
        """
        Return memory bucket statistics (including domain subdirs).
        返回记忆桶的统计数据。
        """
        stats = {
            "permanent_count": 0,
            "dynamic_count": 0,
            "archive_count": 0,
            "feel_count": 0,
            "total_size_kb": 0.0,
            "domains": {},
        }

        for subdir, key in [
            (self.permanent_dir, "permanent_count"),
            (self.dynamic_dir, "dynamic_count"),
            (self.archive_dir, "archive_count"),
            (self.feel_dir, "feel_count"),
            (self.knowledge_dir, "knowledge_count"),
        ]:
            if not os.path.exists(subdir):
                continue
            for root, _, files in os.walk(subdir):
                for f in files:
                    if f.endswith(".md"):
                        stats[key] += 1
                        fpath = os.path.join(root, f)
                        try:
                            stats["total_size_kb"] += os.path.getsize(fpath) / 1024
                        except OSError:
                            pass
                        # Per-domain counts / 每个域的桶数量
                        domain_name = os.path.basename(root)
                        if domain_name != os.path.basename(subdir):
                            stats["domains"][domain_name] = stats["domains"].get(domain_name, 0) + 1

        return stats

    # ---------------------------------------------------------
    # Archive bucket (move from permanent/dynamic into archive)
    # 归档桶（从 permanent/dynamic 移入 archive）
    # Called by decay engine to simulate "forgetting"
    # 由衰减引擎调用，模拟"遗忘"
    # ---------------------------------------------------------
    async def archive(self, bucket_id: str) -> bool:
        """
        Move a bucket into the archive directory (preserving domain subdirs).
        将指定桶移入归档目录（保留域子目录结构）。
        """
        file_path = self._find_bucket_file(bucket_id)
        if not file_path:
            return False

        try:
            # Read once, get domain info and update type / 一次性读取
            post = self._load_post_safe(file_path)
            self._reject_if_immutable(post, bucket_id)
            domain = post.get("domain", ["未分类"])
            primary_domain = sanitize_name(domain[0]) if domain else "未分类"
            archive_subdir = os.path.join(self.archive_dir, primary_domain)
            os.makedirs(archive_subdir, exist_ok=True)

            dest = safe_path(archive_subdir, os.path.basename(file_path))

            # Update type marker then move file / 更新类型标记后移动文件
            post["type"] = "archived"
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(frontmatter.dumps(post))

            # Use shutil.move for cross-filesystem safety
            # 使用 shutil.move 保证跨文件系统安全
            shutil.move(file_path, str(dest))
        except MemoryImmutableError:
            raise
        except Exception as e:
            logger.error(
                f"Failed to archive bucket / 归档桶失败: {bucket_id}: {e}"
            )
            return False

        logger.info(f"Archived bucket / 归档记忆桶: {bucket_id} → archive/{primary_domain}/")
        self._index_upsert_by_id(bucket_id)
        try:
            from audit_hooks import after_bucket_write
            await after_bucket_write(self, bucket_id, "archive")
        except Exception:
            pass
        return True

    # ---------------------------------------------------------
    # Internal: find bucket file across all three directories
    # 内部：在三个目录中查找桶文件
    # ---------------------------------------------------------
    def _find_bucket_file(self, bucket_id: str) -> Optional[str]:
        """
        Recursively search permanent/dynamic/archive for a bucket file
        matching the given ID.
        在 permanent/dynamic/archive 中递归查找指定 ID 的桶文件。
        """
        if not bucket_id:
            return None
        for dir_path in [self.permanent_dir, self.dynamic_dir, self.archive_dir, self.feel_dir, self.knowledge_dir]:
            if not os.path.exists(dir_path):
                continue
            for root, _, files in os.walk(dir_path):
                for fname in files:
                    if not fname.endswith(".md"):
                        continue
                    # Match by exact ID segment in filename
                    # 通过文件名中的 ID 片段精确匹配
                    name_part = fname[:-3]  # remove .md
                    if name_part == bucket_id or name_part.endswith(f"_{bucket_id}"):
                        return os.path.join(root, fname)
        return None

    # ---------------------------------------------------------
    # Phase 1 helper: ensure custom_scores has all dimension fields
    # ---------------------------------------------------------
    def _migrate_legacy_custom_scores(self, cs: dict) -> dict:
        """Map retired dimension keys when loading old bucket files."""
        out = dict(cs)
        if "inspiration" not in out and out.get("want_to_discuss") is not None:
            out["inspiration"] = out["want_to_discuss"]
        if "openness" not in out and out.get("personal_relevance") is not None:
            out["openness"] = out["personal_relevance"]
        return out

    def _ensure_custom_scores_defaults(self, cs: dict | None) -> dict:
        """Return complete custom_scores: 五维 0~1 + source_type（待办/actionability 已移出）。"""
        if not isinstance(cs, dict):
            cs = {}
        cs = self._migrate_legacy_custom_scores(cs)
        defaults = {
            "interest": 0.5,
            "inspiration": 0.5,
            "openness": 0.5,
            "certainty": 0.5,
            "novelty": 0.5,
            "source_type": "legacy",
        }
        result = {}
        for k, default_val in defaults.items():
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
        # Pass through any extra keys not in the default set (e.g. confidence, category, language)
        for k, v in cs.items():
            if k in defaults:
                continue
            if k in self.COUNT_SCORE_KEYS:
                try:
                    result[k] = max(0, int(v))
                except (TypeError, ValueError):
                    result[k] = 0
            elif k in self.SCORE_CLAMP_KEYS or isinstance(v, (int, float)):
                try:
                    result[k] = round(clamp_score(float(v)), 4)
                except (TypeError, ValueError):
                    result[k] = v
            else:
                result[k] = v
        return result

    @staticmethod
    def _get_cs_value(metadata: dict, key: str, default=0.0):
        cs = metadata.get("custom_scores") or {}
        if isinstance(cs, dict) and key in cs:
            return cs[key]
        return metadata.get(key, default)

    def _append_correction_note(self, existing: str | None, note: str) -> str:
        note = str(note or "").strip()
        if not note:
            return str(existing or "").strip()[:4000]
        stamp = now_iso()[:19]
        line = f"[{stamp}] {note}"
        merged = f"{existing}\n{line}".strip() if existing else line
        return merged[:4000]

    async def apply_memory_feedback(
        self,
        bucket_id: str,
        action: str,
        *,
        notes: str | None = None,
        target_id: str | None = None,
        split_content: str | None = None,
        resolved: bool | None = None,
    ) -> dict:
        """
        User correction / feedback loop for ordinary memories (not knowledge).

        Actions:
          helpful      → feedback_score + boost, certainty + boost/2
          not_helpful  → feedback_score - penalty, certainty - penalty/2
          mark_wrong   → stronger penalty, optional resolved + correction_notes
          merge        → merge bucket_id into target_id (source deleted)
          split        → extract split_content into a new sibling bucket
        """
        bucket = await self.get(bucket_id)
        if not bucket:
            return {"error": f"Memory not found: {bucket_id}"}

        meta = bucket.get("metadata") or {}
        btype = str(meta.get("type", "dynamic")).lower()
        if btype == "knowledge":
            return {"error": "Use knowledge feedback for knowledge-type buckets"}

        action = str(action or "").strip().lower().replace("-", "_")
        allowed = {"helpful", "not_helpful", "mark_wrong", "merge", "split"}
        if action not in allowed:
            return {"error": f"Unknown feedback action: {action}"}

        if action == "merge":
            return await self._feedback_merge(bucket, bucket_id, target_id, notes)
        if action == "split":
            return await self._feedback_split(bucket, bucket_id, split_content, notes)

        cs = dict(meta.get("custom_scores") or {})
        fb_before = clamp_score(float(self._get_cs_value(meta, "feedback_score", 0.5)))
        cert_before = clamp_score(float(self._get_cs_value(meta, "certainty", 0.5)))
        fb_count = int(self._get_cs_value(meta, "feedback_count", 0)) + 1

        if action == "helpful":
            fb_after = clamp_score(fb_before + self.feedback_boost)
            cert_after = clamp_score(cert_before + self.feedback_boost / 2)
        elif action == "not_helpful":
            fb_after = clamp_score(fb_before - self.feedback_penalty)
            cert_after = clamp_score(cert_before - self.feedback_penalty / 2)
        else:  # mark_wrong
            fb_after = clamp_score(fb_before - self.feedback_wrong_penalty)
            cert_after = clamp_score(cert_before - self.feedback_wrong_penalty)

        update_kwargs: dict = {
            "custom_scores": {
                "feedback_score": round(fb_after, 4),
                "certainty": round(cert_after, 4),
                "feedback_count": fb_count,
            },
        }
        if notes:
            existing_notes = meta.get("correction_notes") or ""
            update_kwargs["correction_notes"] = self._append_correction_note(existing_notes, notes)
        elif action == "mark_wrong" and not notes:
            existing_notes = meta.get("correction_notes") or ""
            update_kwargs["correction_notes"] = self._append_correction_note(
                existing_notes, "marked wrong by user",
            )
        if action == "mark_wrong":
            update_kwargs["resolved"] = True if resolved is None else bool(resolved)

        ok = await self.update(bucket_id, **update_kwargs)
        if not ok:
            return {"error": "Failed to apply feedback"}

        logger.info(
            "Memory feedback %s %s: feedback %.2f→%.2f certainty %.2f→%.2f",
            bucket_id, action, fb_before, fb_after, cert_before, cert_after,
        )
        return {
            "id": bucket_id,
            "action": action,
            "feedback_score_before": round(fb_before, 4),
            "feedback_score_after": round(fb_after, 4),
            "certainty_before": round(cert_before, 4),
            "certainty_after": round(cert_after, 4),
            "feedback_count": fb_count,
            "correction_notes": update_kwargs.get("correction_notes"),
        }

    async def _feedback_merge(
        self,
        source: dict,
        source_id: str,
        target_id: str | None,
        notes: str | None,
    ) -> dict:
        target_id = str(target_id or "").strip()
        if not target_id:
            return {"error": "target_id is required for merge"}
        if target_id == source_id:
            return {"error": "Cannot merge a memory into itself"}

        target = await self.get(target_id)
        if not target:
            return {"error": f"Merge target not found: {target_id}"}
        if str((target.get("metadata") or {}).get("type", "")).lower() == "knowledge":
            return {"error": "Cannot merge into knowledge-type buckets"}

        src_meta = source.get("metadata") or {}
        tgt_meta = target.get("metadata") or {}
        src_text = (source.get("content") or "").strip()
        tgt_text = (target.get("content") or "").strip()
        merged_text = f"{tgt_text}\n\n{src_text}".strip() if src_text else tgt_text

        all_tags = list(dict.fromkeys((tgt_meta.get("tags") or []) + (src_meta.get("tags") or [])))
        all_domains = list(dict.fromkeys((tgt_meta.get("domain") or []) + (src_meta.get("domain") or [])))
        max_imp = max(int(tgt_meta.get("importance", 5)), int(src_meta.get("importance", 5)))

        tgt_cs = dict(tgt_meta.get("custom_scores") or {})
        src_cs = dict(src_meta.get("custom_scores") or {})
        fb_tgt = clamp_score(float(tgt_cs.get("feedback_score", 0.5)))
        fb_src = clamp_score(float(src_cs.get("feedback_score", 0.5)))
        cert_tgt = clamp_score(float(tgt_cs.get("certainty", 0.5)))
        cert_src = clamp_score(float(src_cs.get("certainty", 0.5)))
        tgt_cs["feedback_score"] = round(clamp_score((fb_tgt + fb_src) / 2), 4)
        tgt_cs["certainty"] = round(clamp_score((cert_tgt + cert_src) / 2), 4)
        tgt_cs["feedback_count"] = int(tgt_cs.get("feedback_count", 0) or 0) + 1

        note_line = notes or f"merged from {source_id}"
        correction_notes = self._append_correction_note(
            tgt_meta.get("correction_notes"), note_line,
        )

        ok = await self.update(
            target_id,
            content=merged_text,
            tags=all_tags,
            domain=all_domains,
            importance=max_imp,
            custom_scores=tgt_cs,
            correction_notes=correction_notes,
        )
        if not ok:
            return {"error": "Failed to update merge target"}

        deleted = await self.delete(source_id)
        if not deleted:
            return {"error": "Merge target updated but source delete failed", "target_id": target_id}

        return {
            "action": "merge",
            "id": source_id,
            "target_id": target_id,
            "merged_from": source_id,
            "feedback_score_after": tgt_cs["feedback_score"],
            "certainty_after": tgt_cs["certainty"],
            "correction_notes": correction_notes,
        }

    async def _feedback_split(
        self,
        source: dict,
        source_id: str,
        split_content: str | None,
        notes: str | None,
    ) -> dict:
        split_content = (split_content or "").strip()
        if not split_content:
            return {"error": "split_content is required for split"}

        src_meta = source.get("metadata") or {}
        src_text = source.get("content") or ""
        if split_content not in src_text:
            return {"error": "split_content not found in source memory body"}

        new_id = await self.create(
            content=split_content,
            name=f"{src_meta.get('name', source_id)} (split)",
            domain=list(src_meta.get("domain") or []),
            tags=list(src_meta.get("tags") or []),
            importance=int(src_meta.get("importance", 5)),
            valence=float(src_meta.get("valence", 0.5)),
            arousal=float(src_meta.get("arousal", 0.3)),
            bucket_type=str(src_meta.get("type", "dynamic")),
            custom_scores={
                "feedback_score": clamp_score(float(self._get_cs_value(src_meta, "feedback_score", 0.5))),
                "certainty": clamp_score(float(self._get_cs_value(src_meta, "certainty", 0.5))),
            },
        )

        remaining = src_text.replace(split_content, "", 1).strip()
        note_line = notes or f"split into {new_id}"
        correction_notes = self._append_correction_note(
            src_meta.get("correction_notes"), note_line,
        )
        ok = await self.update(
            source_id,
            content=remaining or src_text,
            correction_notes=correction_notes,
            custom_scores={"feedback_count": int(self._get_cs_value(src_meta, "feedback_count", 0)) + 1},
        )
        if not ok:
            return {"error": "Split child created but source update failed", "new_bucket_id": new_id}

        return {
            "action": "split",
            "id": source_id,
            "new_bucket_id": new_id,
            "split_from": source_id,
            "correction_notes": correction_notes,
        }

    # ---------------------------------------------------------
    # Internal: safe frontmatter load with explicit UTF-8 (Phase 1 requirement)
    # ---------------------------------------------------------
    def _load_post_safe(self, file_path: str):
        """Load frontmatter with explicit utf-8 to avoid Windows encoding issues."""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                return frontmatter.loads(f.read())
        except Exception as e:
            logger.warning(f"Failed to safely load frontmatter: {file_path}: {e}")
            raise

    # ---------------------------------------------------------
    # Internal: load bucket data from .md file
    # 内部：从 .md 文件加载桶数据
    # ---------------------------------------------------------
    def _load_bucket(self, file_path: str) -> Optional[dict]:
        """
        Parse a Markdown file and return structured bucket data.
        解析 Markdown 文件，返回桶的结构化数据。
        """
        try:
            post = self._load_post_safe(file_path)
            meta = dict(post.metadata)
            is_child = (
                meta.get("type") == "chunk"
                and int(meta.get("chunk_index", 0) or 0) > 0
            )
            if not is_child:
                meta["custom_scores"] = self._ensure_custom_scores_defaults(
                    meta.get("custom_scores"),
                )
            return {
                "id": post.get("id", Path(file_path).stem),
                "metadata": meta,
                "content": post.content,
                "path": file_path,
            }
        except Exception as e:
            logger.warning(
                f"Failed to load bucket file / 加载桶文件失败: {file_path}: {e}"
            )
            return None
