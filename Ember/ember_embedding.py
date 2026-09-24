# ============================================================
# Module: Cognitive Embedding Store (ember_embedding.py)
#
# The single vector store for Ember (cards + EventLogEntry vectors).
# DB: buckets/ember_embeddings.db, (item_id, item_type) composite key.
#
# Design constraints:
#   - No API client is constructed at module top level (lazy init)
#   - Cosine similarity is a pure static function (zero deps)
#   - API calls (OpenAI / Ollama) go through a lazily-created client
# ============================================================

from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import asyncio
from dataclasses import dataclass
from typing import Optional

import httpx
from openai import AsyncOpenAI

from env_config import get_env, resolve_api_key

logger = logging.getLogger("ember.ember_embedding")


@dataclass
class _EmbedWriteJob:
    item_id: str
    item_type: str
    text: str
    retries: int = 0


class EmberEmbeddingStore:
    """
    Card / cognitive pipeline embedding store.

    OpenAI-compatible (or Ollama direct HTTP) embedding calls over a SQLite DB
    keyed by (item_id, item_type).

    Usage:
        store = EmberEmbeddingStore(config)
        await store.upsert("summary_abc", "summary", "card text...")
        results = await store.search_by_vector(synth_vec, top_k=5, min_cosine=0.55)
    """

    def __init__(self, config: dict):
        self._apply_api_config(config)

        # --- SQLite: independent of old embeddings.db ---
        buckets_dir = config.get("buckets_dir", "buckets")
        self.db_path = os.path.join(buckets_dir, "ember_embeddings.db")

        # --- Lazy API client (NOT constructed here, avoids circular imports) ---
        self._api_client: AsyncOpenAI | None = None
        self._api_client_ready = False
        self._api_sem = asyncio.Semaphore(4)
        self._api_delay = 0.05

        # --- Metadata validation ---
        self._stored_model: str | None = None
        self._stored_dimension: int | None = None
        self.needs_backfill = False

        # --- Async write queue (lightweight, single worker) ---
        self._write_queue: asyncio.Queue[_EmbedWriteJob] | None = None
        self._write_worker_task: asyncio.Task | None = None
        self._write_worker_running = False
        self._write_max_retries = 2
        self._write_queue_size = 500

        # --- Init DB ---
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_db()

    def _apply_api_config(self, config: dict) -> None:
        """Read API / model / enable flags from config (used by __init__ and reload_config)."""
        embed_cfg = config.get("embedding", {}) or {}
        dehy_cfg = config.get("dehydration", {}) or {}

        self.api_key = (
            (embed_cfg.get("api_key") or "").strip()
            or os.getenv("REVERIE_EMBEDDING_API_KEY", "").strip()
            or resolve_api_key(config)
        )
        self.base_url = (
            (embed_cfg.get("base_url") or "").strip()
            or (dehy_cfg.get("base_url") or "").strip()
            or "https://dashscope.aliyuncs.com/compatible-mode/v1"
        )
        self.model = embed_cfg.get("model", "text-embedding-v4")
        self.enabled = bool(self.api_key) and embed_cfg.get("enabled", True)

        chunk_cfg = config.get("chunk", {}) or {}
        self.embedding_truncate_chars = int(chunk_cfg.get("embedding_chunk_tokens", 512))

        # 摘要分句子向量（整卡 + 分句取 max 融合）：开关在 surfacing 段
        surf_cfg = config.get("surfacing", {}) or {}
        self.summary_split_enabled = bool(surf_cfg.get("emb_summary_split", False))

        # --- Ollama detection ---
        self._embeddings_url = self._resolve_embeddings_url(self.base_url)
        self.use_direct_http = self._is_ollama_backend()

    def reload_config(self, config: dict) -> None:
        """Hot-reload API key / base_url / model / enabled in place.

        Consumers keep the same instance; the lazy API client is rebuilt on
        next use. DB path is intentionally not changed.
        """
        self._apply_api_config(config)
        self._api_client = None
        self._api_client_ready = False

    # ---------------------------------------------------------
    # Pure static methods (zero deps)
    # ---------------------------------------------------------

    @staticmethod
    def _resolve_embeddings_url(base_url: str) -> str:
        base = (base_url or "http://localhost:11434/v1").strip().rstrip("/")
        if base.endswith("/embeddings"):
            return base
        return f"{base}/embeddings"

    def _is_ollama_backend(self) -> bool:
        url = (self.base_url or "").lower()
        key = (self.api_key or "").lower()
        return "11434" in url or "ollama" in url or key == "ollama"

    @staticmethod
    def cosine_similarity(a: list[float], b: list[float]) -> float:
        """Pure function: cosine similarity between two vectors."""
        if len(a) != len(b) or not a:
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    # ---------------------------------------------------------
    # Lazy API client (avoids circular imports)
    # ---------------------------------------------------------

    def _ensure_client(self) -> None:
        """Lazily create API client on first use."""
        if self._api_client_ready:
            return
        if not self.enabled:
            self._api_client_ready = True
            return
        if self.use_direct_http:
            self._api_client_ready = True
            return
        try:
            self._api_client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=30.0,
            )
        except Exception as e:
            logger.warning(f"EmberEmbeddingStore: failed to create API client: {e}")
            self.enabled = False
        self._api_client_ready = True

    # ---------------------------------------------------------
    # SQLite init
    # ---------------------------------------------------------

    def _init_db(self) -> None:
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ember_embeddings (
                item_id   TEXT NOT NULL,
                item_type TEXT NOT NULL CHECK (item_type IN ('summary', 'event', 'card')),
                embedding TEXT NOT NULL,
                model_name TEXT NOT NULL DEFAULT '',
                dimension INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (item_id, item_type)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ce_metadata (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                model_name TEXT NOT NULL,
                dimension INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.commit()
        self._migrate_card_item_type(conn)

        row = conn.execute(
            "SELECT model_name, dimension FROM ce_metadata WHERE id = 1"
        ).fetchone()
        if row:
            self._stored_model = row[0]
            self._stored_dimension = int(row[1])
            if self._stored_model != self.model:
                logger.warning(
                    "ember_embeddings.db model mismatch: stored=%r, config=%r. "
                    "Set needs_backfill=True and rebuild vectors.",
                    self._stored_model, self.model,
                )
                self.needs_backfill = True
        conn.close()

    def _migrate_card_item_type(self, conn: sqlite3.Connection) -> None:
        """Allow item_type='card' in legacy DBs created before card vectors."""
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='ember_embeddings'"
        ).fetchone()
        if not row or not row[0] or "'card'" in row[0]:
            return
        conn.execute("""
            CREATE TABLE ember_embeddings__card_migration (
                item_id   TEXT NOT NULL,
                item_type TEXT NOT NULL CHECK (item_type IN ('summary', 'event', 'card')),
                embedding TEXT NOT NULL,
                model_name TEXT NOT NULL DEFAULT '',
                dimension INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (item_id, item_type)
            )
        """)
        conn.execute(
            "INSERT INTO ember_embeddings__card_migration "
            "SELECT item_id, item_type, embedding, model_name, dimension, updated_at "
            "FROM ember_embeddings"
        )
        conn.execute("DROP TABLE ember_embeddings")
        conn.execute(
            "ALTER TABLE ember_embeddings__card_migration RENAME TO ember_embeddings"
        )
        conn.commit()
        logger.info("ember_embeddings.db migrated: item_type now includes 'card'")

    # ---------------------------------------------------------
    # API calls (private, rate-limited)
    # ---------------------------------------------------------

    async def _generate_embedding(self, text: str) -> list[float]:
        if not self.enabled:
            return []
        if not text or not text.strip():
            return []

        self._ensure_client()
        truncated = text[:self.embedding_truncate_chars]

        async with self._api_sem:
            await asyncio.sleep(self._api_delay)
            if self.use_direct_http:
                return await self._generate_embedding_httpx(truncated)
            return await self._generate_embedding_openai(truncated)

    async def _generate_embedding_httpx(self, text: str) -> list[float]:
        payload = {"model": self.model, "input": text}
        try:
            async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
                resp = await client.post(self._embeddings_url, json=payload)
                resp.raise_for_status()
                body = resp.json()
            data = body.get("data") or []
            if data and isinstance(data[0], dict) and data[0].get("embedding"):
                return data[0]["embedding"]
            logger.warning(f"Ollama embedding response missing data[0].embedding: {repr(body)[:200]}")
            return []
        except Exception as e:
            logger.warning(f"EmberEmbeddingStore HTTP error ({self._embeddings_url}): {e}")
            return []

    async def _generate_embedding_openai(self, text: str) -> list[float]:
        if self._api_client is None:
            return []
        try:
            response = await self._api_client.embeddings.create(
                model=self.model,
                input=text,
            )
            if response.data and len(response.data) > 0:
                return response.data[0].embedding
            return []
        except Exception as e:
            logger.warning(f"EmberEmbeddingStore OpenAI error: {e}")
            return []

    # ---------------------------------------------------------
    # Write
    # ---------------------------------------------------------

    async def _store_embedding(self, item_id: str, item_type: str, embedding: list[float]) -> None:
        from utils import now_iso
        dim = len(embedding)
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            """INSERT OR REPLACE INTO ember_embeddings
               (item_id, item_type, embedding, model_name, dimension, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (item_id, item_type, json.dumps(embedding), self.model, dim, now_iso()),
        )
        conn.commit()
        conn.close()

        if self._stored_model != self.model or self._stored_dimension != dim:
            conn2 = sqlite3.connect(self.db_path)
            conn2.execute(
                """INSERT OR REPLACE INTO ce_metadata (id, model_name, dimension, created_at)
                   VALUES (1, ?, ?, ?)""",
                (self.model, dim, now_iso()),
            )
            conn2.commit()
            conn2.close()
            self._stored_model = self.model
            self._stored_dimension = dim
            self.needs_backfill = False

    async def generate_and_store(self, item_id: str, item_type: str, text: str) -> bool:
        """Generate embedding and store. Returns True on success."""
        if not self.enabled or not text or not text.strip():
            return False
        try:
            embedding = await self._generate_embedding(text)
            if not embedding:
                return False
            await self._store_embedding(item_id, item_type, embedding)
            return True
        except Exception as e:
            logger.warning(f"EmberEmbeddingStore generate_and_store failed for {item_id}: {e}")
            return False

    _SUMMARY_SPLIT_RE = re.compile(r"[。；;！!？?\n]+")
    SUMMARY_SPLIT_SEP = "#s"

    @classmethod
    def split_summary_sentences(cls, summary: str) -> list[str]:
        """Split a card summary into sentence chunks for sub-vector indexing."""
        return [p.strip() for p in cls._SUMMARY_SPLIT_RE.split(summary or "") if p.strip()]

    @classmethod
    def summary_item_id(cls, card_id: str, idx: int) -> str:
        return f"{card_id}{cls.SUMMARY_SPLIT_SEP}{idx}"

    @classmethod
    def card_id_from_summary_item(cls, item_id: str) -> str | None:
        if cls.SUMMARY_SPLIT_SEP not in item_id:
            return None
        return item_id.split(cls.SUMMARY_SPLIT_SEP, 1)[0]

    async def store_card_vectors(self, card_id: str, card_text: str, summary_text: str) -> int:
        """Store whole-card vector + (optional) per-sentence summary vectors.

        Returns number of vectors stored.
        """
        n = 0
        if card_text and card_text.strip():
            if await self.generate_and_store(card_id, "card", card_text):
                n += 1
        if self.summary_split_enabled:
            for i, s in enumerate(self.split_summary_sentences(summary_text)):
                if await self.generate_and_store(self.summary_item_id(card_id, i), "summary", s):
                    n += 1
        return n

    # ---------------------------------------------------------
    # Async write queue (lightweight)
    # ---------------------------------------------------------

    async def ensure_write_worker(self) -> None:
        if not self.enabled or self._write_worker_running:
            return
        self._write_queue = asyncio.Queue(maxsize=self._write_queue_size)
        self._write_worker_running = True
        self._write_worker_task = asyncio.create_task(self._write_worker_loop())
        logger.info("EmberEmbeddingStore write worker started")

    async def enqueue_write(self, item_id: str, item_type: str, text: str) -> bool:
        if not self.enabled or not item_id or not text or not str(text).strip():
            return False
        await self.ensure_write_worker()
        if self._write_queue is None:
            return False
        job = _EmbedWriteJob(item_id=item_id, item_type=item_type, text=str(text))
        try:
            self._write_queue.put_nowait(job)
            return True
        except asyncio.QueueFull:
            logger.warning("EmberEmbeddingStore write queue full; set needs_backfill")
            self.needs_backfill = True
            return False

    async def _write_worker_loop(self) -> None:
        while self._write_worker_running or (
            self._write_queue is not None and not self._write_queue.empty()
        ):
            try:
                job = await asyncio.wait_for(self._write_queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            try:
                ok = await self.generate_and_store(job.item_id, job.item_type, job.text)
                if not ok and job.retries < self._write_max_retries:
                    job.retries += 1
                    try:
                        self._write_queue.put_nowait(job)
                    except asyncio.QueueFull:
                        self.needs_backfill = True
                elif not ok:
                    self.needs_backfill = True
            except Exception as e:
                logger.warning(f"EmberEmbeddingStore worker error: {e}")
                if job.retries < self._write_max_retries:
                    job.retries += 1
                    try:
                        self._write_queue.put_nowait(job)
                    except asyncio.QueueFull:
                        self.needs_backfill = True
                else:
                    self.needs_backfill = True
            finally:
                self._write_queue.task_done()

    async def stop_write_worker(self) -> None:
        if not self._write_worker_running:
            return
        self._write_worker_running = False
        if self._write_queue is not None:
            try:
                await asyncio.wait_for(self._write_queue.join(), timeout=30.0)
            except asyncio.TimeoutError:
                logger.warning("EmberEmbeddingStore worker shutdown timeout")
        if self._write_worker_task:
            self._write_worker_task.cancel()
            try:
                await self._write_worker_task
            except asyncio.CancelledError:
                pass
        self._write_worker_task = None
        self._write_queue = None
        logger.info("EmberEmbeddingStore write worker stopped")

    # ---------------------------------------------------------
    # Read
    # ---------------------------------------------------------

    async def get_embedding(self, item_id: str) -> list[float] | None:
        """Read single embedding. Returns None if not found or parse error."""
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT embedding FROM ember_embeddings WHERE item_id = ?",
            (item_id,),
        ).fetchone()
        conn.close()
        if row:
            try:
                return json.loads(row[0])
            except json.JSONDecodeError:
                return None
        return None

    async def delete_embedding(self, item_id: str) -> None:
        conn = sqlite3.connect(self.db_path)
        conn.execute("DELETE FROM ember_embeddings WHERE item_id = ?", (item_id,))
        conn.commit()
        conn.close()

    async def delete(self, item_id: str, item_type: str) -> None:
        """Delete embedding by (item_id, item_type)."""
        if not item_id or not item_type:
            return
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "DELETE FROM ember_embeddings WHERE item_id = ? AND item_type = ?",
            (item_id, item_type),
        )
        conn.commit()
        conn.close()

    # ---------------------------------------------------------
    # Search
    # ---------------------------------------------------------

    async def search_by_vector(
        self,
        vector: list[float],
        top_k: int = 10,
        min_cosine: float = 0.0,
        item_type: str | None = None,
    ) -> list[tuple[str, str, float]]:
        """
        Search by vector. Returns [(item_id, item_type, similarity), ...] sorted desc.
        Optional item_type filter: "summary", "event", or None for all.
        """
        if not self.enabled or not vector:
            return []

        conn = sqlite3.connect(self.db_path)
        if item_type:
            rows = conn.execute(
                "SELECT item_id, item_type, embedding FROM ember_embeddings WHERE item_type = ?",
                (item_type,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT item_id, item_type, embedding FROM ember_embeddings"
            ).fetchall()
        conn.close()

        if not rows:
            return []

        results: list[tuple[str, str, float]] = []
        for item_id, itype, emb_json in rows:
            try:
                stored_embedding = json.loads(emb_json)
                sim = self.cosine_similarity(vector, stored_embedding)
                if sim >= min_cosine:
                    results.append((item_id, itype, sim))
            except (json.JSONDecodeError, Exception):
                continue

        results.sort(key=lambda x: x[2], reverse=True)
        return results[:top_k]

    async def search_by_text(
        self,
        query: str,
        top_k: int = 10,
        min_cosine: float = 0.0,
        item_type: str | None = None,
    ) -> list[tuple[str, str, float]]:
        """Convert text query to vector then search."""
        if not self.enabled or not query or not query.strip():
            return []

        query_embedding = await self._generate_embedding(query)
        if not query_embedding:
            return []

        return await self.search_by_vector(
            query_embedding, top_k=top_k, min_cosine=min_cosine, item_type=item_type,
        )

    # ---------------------------------------------------------
    # Batch operations
    # ---------------------------------------------------------

    async def get_embeddings_batch(
        self, item_ids: list[str]
    ) -> dict[str, list[float]]:
        """Batch read. Returns {item_id: vector}."""
        if not item_ids:
            return {}
        conn = sqlite3.connect(self.db_path)
        placeholders = ",".join("?" for _ in item_ids)
        rows = conn.execute(
            f"SELECT item_id, embedding FROM ember_embeddings WHERE item_id IN ({placeholders})",
            item_ids,
        ).fetchall()
        conn.close()

        result: dict[str, list[float]] = {}
        for item_id, emb_json in rows:
            try:
                result[item_id] = json.loads(emb_json)
            except json.JSONDecodeError:
                pass
        return result

    async def list_all_ids(self, item_type: str | None = None) -> list[tuple[str, str]]:
        """List all stored (item_id, item_type) pairs."""
        conn = sqlite3.connect(self.db_path)
        if item_type:
            rows = conn.execute(
                "SELECT item_id, item_type FROM ember_embeddings WHERE item_type = ?",
                (item_type,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT item_id, item_type FROM ember_embeddings"
            ).fetchall()
        conn.close()
        return [(r[0], r[1]) for r in rows]

    async def count(self, item_type: str | None = None) -> int:
        conn = sqlite3.connect(self.db_path)
        if item_type:
            row = conn.execute(
                "SELECT COUNT(*) FROM ember_embeddings WHERE item_type = ?",
                (item_type,),
            ).fetchone()
        else:
            row = conn.execute("SELECT COUNT(*) FROM ember_embeddings").fetchone()
        conn.close()
        return row[0] if row else 0

    # ---------------------------------------------------------
    # Stats
    # ---------------------------------------------------------

    async def stats(self) -> dict:
        conn = sqlite3.connect(self.db_path)
        total = conn.execute("SELECT COUNT(*) FROM ember_embeddings").fetchone()[0]
        by_type = {}
        for row in conn.execute(
            "SELECT item_type, COUNT(*) as cnt FROM ember_embeddings GROUP BY item_type"
        ).fetchall():
            by_type[row[0]] = row[1]
        conn.close()
        return {
            "db_path": self.db_path,
            "enabled": self.enabled,
            "model": self.model,
            "total": total,
            "by_type": by_type,
            "needs_backfill": self.needs_backfill,
        }
