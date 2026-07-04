# ============================================================
# Module: Memory Dedup Engine (dedup_engine.py)
# Exact content-hash dedup (no embedding required) +
# cosine-similarity dedup for near-duplicates.
# ============================================================

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections import defaultdict
from datetime import datetime
from typing import TYPE_CHECKING

from embedding_engine import EmbeddingEngine
from utils import normalize_project_id

if TYPE_CHECKING:
    from bucket_manager import BucketManager
    from dehydrator import Dehydrator

logger = logging.getLogger("ember.dedup")

_WS_RE = re.compile(r"\s+")


def normalize_content(text: str) -> str:
    """Normalize body text for exact-duplicate comparison."""
    return _WS_RE.sub(" ", (text or "").strip())


def content_hash(text: str) -> str:
    return hashlib.sha256(normalize_content(text).encode("utf-8")).hexdigest()


# Common Chinese pronouns / function words that should not be treated as missing entities.
_COMMON_FUNCTION_WORDS: set[str] = {
    "他", "她", "它", "他们", "她们", "它们", "自己", "别人",
    "我的", "你的", "他的", "她的", "它的", "我们的", "你们的", "他们的",
    "这个", "那个", "这些", "那些", "什么", "怎么", "为什么", "哪个",
    "因为", "所以", "但是", "而且", "虽然", "如果", "可以", "没有",
    "不是", "就是", "一个", "这个", "那个", "我们", "你们", "他们",
    "已经", "还是", "或者", "然后", "之后", "之前", "现在", "时候",
    "知道", "觉得", "看到", "想到", "听到", "做了", "说了", "来了",
    "一点", "一些", "很多", "不少", "一些", "所有",
    "今天", "昨天", "明天", "早上", "晚上", "上午", "下午",
}


def _extract_missing_keywords(
    merged: str,
    *source_texts: str,
) -> list[str]:
    """
    Extract meaningful terms (>=2 CJK characters) from *source_texts
    that do NOT appear in *merged*.
    Skips common function words (pronouns, stopwords, time references).
    """
    missing: list[str] = []
    seen: set[str] = set()
    for src in source_texts:
        if not src:
            continue
        # Split on whitespace and common Chinese punctuation
        tokens = re.split(r"[\s,，。！？、；：""''（）()【】\\[\\]《》/\\|]+", src)
        for tok in tokens:
            tok = tok.strip()
            if len(tok) < 2:
                continue
            if tok in _COMMON_FUNCTION_WORDS:
                continue
            if tok in merged or tok in seen:
                continue
            seen.add(tok)
            missing.append(tok)

    return sorted(missing, key=lambda x: -len(x))[:20]


class DedupEngine:
    """
    Automatic duplicate cleanup.

    Phase 1 — exact hash: identical normalized body, works without embeddings.
    Phase 2 — cosine: near-duplicates among embedded buckets.
  """

    def __init__(
        self,
        config: dict,
        bucket_mgr: "BucketManager",
        embedding_engine: EmbeddingEngine,
        dehydrator: "Dehydrator | None" = None,
    ):
        dedup_cfg = config.get("dedup", {}) or {}
        self.enabled = bool(dedup_cfg.get("enabled", True))
        self.exact_match_enabled = bool(dedup_cfg.get("exact_match_enabled", True))
        self.cosine_threshold = float(dedup_cfg.get("cosine_threshold", 0.90))
        self.min_cluster_size = int(dedup_cfg.get("min_cluster_size", 2))
        self.importance_boost = float(dedup_cfg.get("importance_boost", 0.5))
        self.interest_boost = float(dedup_cfg.get("interest_boost", 0.08))
        self.debounce_seconds = float(dedup_cfg.get("debounce_seconds", 30))
        self.protect_pinned = bool(dedup_cfg.get("protect_pinned", True))
        self.protect_feel = bool(dedup_cfg.get("protect_feel", True))
        self.require_domain_overlap = bool(dedup_cfg.get("require_domain_overlap", False))
        self.use_llm_merge = bool(dedup_cfg.get("use_llm_merge", True))
        self.run_on_startup = bool(dedup_cfg.get("run_on_startup", True))

        self.bucket_mgr = bucket_mgr
        self.embedding_engine = embedding_engine
        self.dehydrator = dehydrator

        self._pending_task: asyncio.Task | None = None
        self._pending_bucket_id: str | None = None
        self._lock = asyncio.Lock()

    def schedule_after_write(self, bucket_id: str) -> None:
        """Debounced local dedup after a memory write (non-blocking)."""
        if not self.enabled or not bucket_id:
            return
        self._pending_bucket_id = bucket_id
        if self._pending_task and not self._pending_task.done():
            self._pending_task.cancel()
        try:
            loop = asyncio.get_running_loop()
            self._pending_task = loop.create_task(self._debounced_local(bucket_id))
        except RuntimeError:
            pass

    async def run_on_startup_if_configured(self) -> None:
        if self.enabled and self.run_on_startup:
            try:
                result = await self.run_full_cycle()
                logger.info(f"Startup dedup: {result}")
            except Exception as e:
                logger.warning(f"Startup dedup failed: {e}")

    async def _debounced_local(self, bucket_id: str) -> None:
        try:
            await asyncio.sleep(self.debounce_seconds)
            if self._pending_bucket_id != bucket_id:
                return
            await self.run_local_cycle(bucket_id)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.warning(f"Local dedup failed for {bucket_id}: {e}")

    async def run_full_cycle(self, dry_run: bool = False) -> dict:
        if not self.enabled:
            return {"status": "disabled", "merged": 0, "deleted": 0}
        async with self._lock:
            return await self._run_cycle(bucket_ids=None, dry_run=dry_run)

    async def run_local_cycle(self, bucket_id: str, dry_run: bool = False) -> dict:
        if not self.enabled:
            return {"status": "disabled", "merged": 0, "deleted": 0}
        async with self._lock:
            return await self._run_cycle(bucket_ids={bucket_id}, dry_run=dry_run)

    async def _run_cycle(
        self,
        bucket_ids: set[str] | None,
        dry_run: bool = False,
    ) -> dict:
        meta_map = await self._load_all_metadata()
        if len(meta_map) < self.min_cluster_size:
            return {"status": "ok", "merged": 0, "deleted": 0, "clusters": 0}

        merged = 0
        deleted = 0
        touched: list[str] = []
        processed_ids: set[str] = set()

        exact_clusters = (
            self._build_exact_clusters(meta_map) if self.exact_match_enabled else []
        )
        for cluster in exact_clusters:
            if len(cluster) < self.min_cluster_size:
                continue
            if bucket_ids is not None and not bucket_ids.intersection(cluster):
                continue
            survivor, losers = self._pick_survivor(cluster, meta_map)
            if not survivor or not losers:
                continue
            if dry_run:
                merged += 1
                deleted += len(losers)
                processed_ids.update(cluster)
                continue
            ok = await self._merge_cluster(
                survivor, losers, meta_map, exact=True,
            )
            if ok:
                merged += 1
                deleted += len(losers)
                touched.append(survivor)
                processed_ids.update(cluster)
                for lid in losers:
                    meta_map.pop(lid, None)

        embed_enabled = (
            self.embedding_engine
            and getattr(self.embedding_engine, "enabled", False)
        )
        if embed_enabled:
            embeddings = await self._load_embeddings()
            remaining = {
                bid: vec for bid, vec in embeddings.items()
                if bid in meta_map and bid not in processed_ids
            }
            cosine_clusters = self._build_cosine_clusters(remaining, meta_map)
            for cluster in cosine_clusters:
                if len(cluster) < self.min_cluster_size:
                    continue
                if bucket_ids is not None and not bucket_ids.intersection(cluster):
                    continue
                survivor, losers = self._pick_survivor(cluster, meta_map)
                if not survivor or not losers:
                    continue
                if dry_run:
                    merged += 1
                    deleted += len(losers)
                    continue
                ok = await self._merge_cluster(
                    survivor, losers, meta_map, exact=False,
                )
                if ok:
                    merged += 1
                    deleted += len(losers)
                    touched.append(survivor)

        total_clusters = len(exact_clusters) + (
            len(cosine_clusters) if embed_enabled else 0
        )
        return {
            "status": "ok",
            "merged": merged,
            "deleted": deleted,
            "clusters": total_clusters,
            "exact_clusters": len(exact_clusters),
            "touched": touched,
            "dry_run": dry_run,
        }

    async def _load_embeddings(self) -> dict[str, list[float]]:
        import json
        import sqlite3

        db_path = self.embedding_engine.db_path
        if not db_path:
            return {}
        conn = sqlite3.connect(db_path)
        rows = conn.execute("SELECT bucket_id, embedding FROM embeddings").fetchall()
        conn.close()

        out: dict[str, list[float]] = {}
        for bucket_id, emb_json in rows:
            try:
                vec = json.loads(emb_json)
                if vec:
                    out[bucket_id] = vec
            except Exception:
                continue
        return out

    async def _load_all_metadata(self) -> dict[str, dict]:
        meta_map: dict[str, dict] = {}
        try:
            all_buckets = await self.bucket_mgr.list_all(
                include_archive=False, include_content=True
            )
        except Exception as e:
            logger.warning(f"Dedup list_all failed: {e}")
            return meta_map
        for b in all_buckets:
            bid = b.get("id")
            if not bid:
                continue
            meta_map[bid] = {
                "metadata": b.get("metadata", {}),
                "content": b.get("content") or "",
            }
        return meta_map

    def _is_protected(self, meta: dict) -> bool:
        m = meta.get("metadata") or meta
        if m.get("immutable"):
            return True
        if self.protect_pinned and (m.get("pinned") or m.get("protected")):
            return True
        if self.protect_feel and m.get("type") == "feel":
            return True
        if m.get("type") == "permanent":
            return True
        return False

    def _domains_overlap(self, a: dict, b: dict) -> bool:
        da = set(a.get("metadata", {}).get("domain") or [])
        db = set(b.get("metadata", {}).get("domain") or [])
        if not da or not db:
            return True
        return bool(da & db)

    def _build_exact_clusters(self, meta_map: dict[str, dict]) -> list[list[str]]:
        groups: dict[tuple[str, str], list[str]] = defaultdict(list)
        for bid, entry in meta_map.items():
            if self._is_protected(entry):
                continue
            body = normalize_content(entry.get("content") or "")
            if len(body) < 4:
                continue
            m = entry.get("metadata") or {}
            pid = normalize_project_id(m.get("project_id", ""))
            groups[(content_hash(body), pid)].append(bid)
        return [g for g in groups.values() if len(g) >= self.min_cluster_size]

    def _build_cosine_clusters(
        self,
        embeddings: dict[str, list[float]],
        meta_map: dict[str, dict],
    ) -> list[list[str]]:
        ids = [
            i for i in embeddings
            if i in meta_map and not self._is_protected(meta_map[i])
        ]
        parent = {i: i for i in ids}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: str, b: str) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                a, b = ids[i], ids[j]
                if self.require_domain_overlap and not self._domains_overlap(meta_map[a], meta_map[b]):
                    continue
                ma = (meta_map[a].get("metadata") or {})
                mb = (meta_map[b].get("metadata") or {})
                if normalize_project_id(ma.get("project_id", "")) != normalize_project_id(mb.get("project_id", "")):
                    continue
                sim = EmbeddingEngine._cosine_similarity(embeddings[a], embeddings[b])
                if sim >= self.cosine_threshold:
                    union(a, b)

        groups: dict[str, list[str]] = defaultdict(list)
        for i in ids:
            groups[find(i)].append(i)
        return [g for g in groups.values() if len(g) >= self.min_cluster_size]

    def _pick_survivor(
        self,
        cluster: list[str],
        meta_map: dict[str, dict],
    ) -> tuple[str | None, list[str]]:
        def score(bid: str) -> tuple:
            m = (meta_map.get(bid) or {}).get("metadata") or {}
            resolved = 1 if m.get("resolved") else 0
            imp = int(m.get("importance", 5))
            last = m.get("last_active") or m.get("created") or ""
            try:
                ts = datetime.fromisoformat(str(last)).timestamp()
            except (ValueError, TypeError):
                ts = 0.0
            has_emb = 0
            return (-resolved, -imp, -ts, has_emb)

        ranked = sorted(cluster, key=score)
        survivor = ranked[0]
        losers = [x for x in ranked[1:] if not self._is_protected(meta_map.get(x, {}))]
        if self._is_protected(meta_map.get(survivor, {})):
            return None, []
        return survivor, losers

    async def _merge_cluster(
        self,
        survivor_id: str,
        loser_ids: list[str],
        meta_map: dict[str, dict],
        *,
        exact: bool = False,
    ) -> bool:
        survivor = meta_map.get(survivor_id) or {}
        surv_meta = survivor.get("metadata") or {}
        merged_content = survivor.get("content") or ""

        all_tags = list(surv_meta.get("tags") or [])
        all_domains = list(surv_meta.get("domain") or [])
        max_imp = int(surv_meta.get("importance", 5))
        vals = [float(surv_meta.get("valence", 0.5))]
        arousals = [float(surv_meta.get("arousal", 0.3))]

        for lid in loser_ids:
            loser = meta_map.get(lid) or {}
            lm = loser.get("metadata") or {}
            text = loser.get("content") or ""
            if text.strip() and not exact:
                if self.use_llm_merge and self.dehydrator and getattr(self.dehydrator, "enabled", False):
                    try:
                        merged_content = await self.dehydrator.merge(merged_content, text)
                    except Exception as e:
                        logger.warning(f"LLM merge failed, concat fallback: {e}")
                        merged_content = f"{merged_content}\n\n{text}".strip()
                else:
                    merged_content = f"{merged_content}\n\n{text}".strip()
            all_tags.extend(lm.get("tags") or [])
            all_domains.extend(lm.get("domain") or [])
            max_imp = max(max_imp, int(lm.get("importance", 5)))
            vals.append(float(lm.get("valence", 0.5)))
            arousals.append(float(lm.get("arousal", 0.3)))

        new_imp = min(10, max_imp + self.importance_boost)
        cs = dict(surv_meta.get("custom_scores") or {})
        interest = float(cs.get("interest", 0.5))
        cs["interest"] = min(1.0, interest + self.interest_boost)

        update_kwargs: dict = {
            "tags": list(dict.fromkeys(all_tags)),
            "domain": list(dict.fromkeys(all_domains)),
            "importance": int(round(new_imp)),
            "valence": round(sum(vals) / len(vals), 2),
            "arousal": round(sum(arousals) / len(arousals), 2),
            "custom_scores": cs,
        }
        if not exact and merged_content != (survivor.get("content") or ""):
            # --- Enrich merged content with missing entities from embedding_text ---
            embed_texts = [surv_meta.get("embedding_text") or ""]
            for lid in loser_ids:
                loser = meta_map.get(lid) or {}
                lm = loser.get("metadata") or {}
                if lm.get("embedding_text"):
                    embed_texts.append(lm["embedding_text"])
            missing = _extract_missing_keywords(merged_content, *embed_texts)
            if missing:
                merged_content = merged_content.rstrip() + (
                    "\n【补充关键词：" + "、".join(missing) + "】"
                )
            update_kwargs["content"] = merged_content

        try:
            await self.bucket_mgr.update(survivor_id, **update_kwargs)
            if (
                not exact
                and "content" in update_kwargs
                and self.embedding_engine
                and getattr(self.embedding_engine, "enabled", False)
            ):
                await self.embedding_engine.generate_and_store(
                    survivor_id, update_kwargs["content"],
                )
            try:
                await self.bucket_mgr.touch(survivor_id)
            except Exception:
                pass
        except Exception as e:
            logger.warning(f"Dedup survivor update failed {survivor_id}: {e}")
            return False

        for lid in loser_ids:
            try:
                ok = await self.bucket_mgr.delete(lid)
                if ok and self.embedding_engine:
                    self.embedding_engine.delete_embedding(lid)
            except Exception as e:
                logger.warning(f"Dedup delete loser {lid} failed: {e}")

        kind = "exact" if exact else "cosine"
        logger.info(f"Dedup ({kind}) merged {len(loser_ids)} into {survivor_id}")
        try:
            from audit_hooks import after_batch_mutation
            await after_batch_mutation(
                f"dedup {kind} merge: {len(loser_ids)} into {survivor_id}",
            )
        except Exception:
            pass
        return True
