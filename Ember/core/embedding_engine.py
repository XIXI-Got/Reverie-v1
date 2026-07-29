# ============================================================
# Module: Embedding Engine (embedding_engine.py)
# 模块：向量化引擎
#
# Generates embeddings via OpenAI-compatible API (default: Bailian/DashScope),
# stores them in SQLite, and provides cosine similarity search.
# 通过 Gemini API（OpenAI 兼容）生成 embedding，
# 存储在 SQLite 中，提供余弦相似度搜索。
#
# Depended on by: server.py, bucket_manager.py
# 被谁依赖：server.py, bucket_manager.py
# ============================================================

import os
import json
import math
import sqlite3
import logging
import asyncio
import contextlib
from dataclasses import dataclass
from typing import Iterator

import httpx
from openai import AsyncOpenAI

from env_config import get_env, resolve_api_key

logger = logging.getLogger("ember.embedding")


@dataclass
class _EmbedWriteJob:
    bucket_id: str
    content: str
    retries: int = 0


class EmbeddingEngine:
    """
    Embedding generation + SQLite vector storage + cosine search.
    向量生成 + SQLite 向量存储 + 余弦搜索。
    """

    def __init__(self, config: dict):
        dehy_cfg = config.get("dehydration", {})
        embed_cfg = config.get("embedding", {})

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
        self.model = embed_cfg.get("model", "nomic-embed-text")
        dim_cfg = embed_cfg.get("dimension")
        self._config_dimension_value = int(dim_cfg) if dim_cfg is not None else None
        self.enabled = bool(self.api_key) and embed_cfg.get("enabled", True)

        # --- Embedding text truncation length (read from chunk config) ---
        chunk_cfg = config.get("chunk", {})
        self.embedding_truncate_chars = int(chunk_cfg.get("embedding_chunk_tokens", 2000))

        # Local Ollama: direct httpx POST (OpenAI SDK may hit system proxy → 502)
        self._embeddings_url = self._resolve_embeddings_url(self.base_url)
        self.use_direct_http = self._is_ollama_backend()

        # --- SQLite path: buckets_dir/embeddings.db ---
        db_path = os.path.join(config["buckets_dir"], "embeddings.db")
        self.db_path = db_path

        # --- Initialize client (remote OpenAI-compatible only; Ollama uses httpx) ---
        if self.enabled and not self.use_direct_http:
            self.client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=30.0,
            )
        else:
            self.client = None

        # --- Metadata validation state (set in _validate_embedding_metadata) ---
        self.metadata_missing = False
        self.metadata_mismatch = False
        self.needs_backfill = False
        self._stored_metadata: dict | None = None

        # --- Async write queue (create/import paths enqueue; worker calls generate_and_store) ---
        self._write_queue_size = int(embed_cfg.get("write_queue_size", 500))
        self._write_worker_count = max(1, int(embed_cfg.get("write_worker_count", 1)))
        self._write_max_retries = max(0, int(embed_cfg.get("write_max_retries", 2)))
        self._write_queue: asyncio.Queue[_EmbedWriteJob] | None = None
        self._write_workers: list[asyncio.Task] = []
        self._write_worker_running = False

        # --- Rate limit: semaphore + delay to avoid API overload (Bailian QPS) ---
        self._api_max_concurrent = max(1, int(embed_cfg.get("api_max_concurrent", 4)))
        self._api_delay = float(embed_cfg.get("api_delay", 0.05))
        self._api_sem = asyncio.Semaphore(self._api_max_concurrent)

        # --- Initialize SQLite ---
        self._init_db()

    @staticmethod
    def _resolve_embeddings_url(base_url: str) -> str:
        """Build POST target, e.g. http://localhost:11434/v1/embeddings."""
        base = (base_url or "http://localhost:11434/v1").strip().rstrip("/")
        if base.endswith("/embeddings"):
            return base
        return f"{base}/embeddings"

    def _is_ollama_backend(self) -> bool:
        url = (self.base_url or "").lower()
        key = (self.api_key or "").lower()
        return "11434" in url or "ollama" in url or key == "ollama"

    def _init_db(self):
        """Create embeddings + metadata tables if not exists."""
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS embeddings (
                    bucket_id TEXT PRIMARY KEY,
                    embedding TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS embedding_metadata (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    model_name TEXT NOT NULL,
                    dimension INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            conn.commit()
        self._validate_embedding_metadata()

    @contextlib.contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        """Open SQLite with WAL; always close (aligns with event_store)."""
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn
        finally:
            conn.close()

    def _read_embedding_metadata(self, conn: sqlite3.Connection | None = None) -> dict | None:
        """Return stored {model_name, dimension, created_at} or None."""
        if conn is not None:
            row = conn.execute(
                "SELECT model_name, dimension, created_at FROM embedding_metadata WHERE id = 1"
            ).fetchone()
            if not row:
                return None
            return {"model_name": row[0], "dimension": int(row[1]), "created_at": row[2]}
        with self._conn() as own:
            return self._read_embedding_metadata(own)

    def _infer_stored_dimension(self, conn: sqlite3.Connection | None = None) -> int | None:
        """Infer vector dimension from the first stored embedding (migration helper)."""
        def _from(c: sqlite3.Connection) -> int | None:
            row = c.execute("SELECT embedding FROM embeddings LIMIT 1").fetchone()
            if not row:
                return None
            try:
                vec = json.loads(row[0])
                return len(vec) if vec else None
            except (json.JSONDecodeError, TypeError):
                return None

        if conn is not None:
            return _from(conn)
        with self._conn() as own:
            return _from(own)

    def _validate_embedding_metadata(self):
        """
        Compare stored metadata vs current config on startup.
        Sets metadata_missing / metadata_mismatch / needs_backfill flags.
        """
        self.metadata_missing = False
        self.metadata_mismatch = False
        self.needs_backfill = False
        self._stored_metadata = None

        with self._conn() as conn:
            meta = self._read_embedding_metadata(conn)
            emb_count = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]

        if meta is None:
            if emb_count > 0:
                inferred_dim = self._infer_stored_dimension()
                self.metadata_missing = True
                self.needs_backfill = True
                logger.warning(
                    "embeddings.db has %d vectors but no model metadata "
                    "(inferred dimension=%s, current model=%r). "
                    "Semantic search may be unreliable — run: python backfill_embeddings.py --rebuild",
                    emb_count,
                    inferred_dim if inferred_dim is not None else "unknown",
                    self.model,
                )
            return

        self._stored_metadata = meta
        stored_model = meta["model_name"]
        stored_dim = meta["dimension"]

        if stored_model != self.model:
            self.metadata_mismatch = True
            self.needs_backfill = True
            logger.warning(
                "Embedding model mismatch: stored=%r, config=%r (dimension=%d). "
                "Run: python backfill_embeddings.py --rebuild",
                stored_model,
                self.model,
                stored_dim,
            )

        if self._config_dimension_value is not None and self._config_dimension_value != stored_dim:
            self.metadata_mismatch = True
            self.needs_backfill = True
            logger.warning(
                "Embedding dimension mismatch: stored=%d, config=%d (model=%r). "
                "Run: python backfill_embeddings.py --rebuild",
                stored_dim,
                self._config_dimension_value,
                self.model,
            )

    def save_embedding_metadata(self, dimension: int):
        """Persist model name + dimension after backfill or first embed."""
        self._write_embedding_metadata(self.model, dimension)

    def _write_embedding_metadata(self, model_name: str, dimension: int):
        """Upsert the singleton metadata row."""
        from utils import now_iso
        ts = now_iso()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO embedding_metadata (id, model_name, dimension, created_at)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    model_name = excluded.model_name,
                    dimension = excluded.dimension,
                    created_at = excluded.created_at
                """,
                (model_name, int(dimension), ts),
            )
            conn.commit()
        self._stored_metadata = {
            "model_name": model_name,
            "dimension": int(dimension),
            "created_at": ts,
        }
        self.metadata_missing = False
        self.metadata_mismatch = False
        self.needs_backfill = False

    # ---------------------------------------------------------
    # Background embedding write queue (non-blocking create/import)
    # 后台 embedding 写入队列：先落盘 .md，再异步生成向量
    # Search may briefly miss new buckets until the worker finishes.
    # ---------------------------------------------------------
    async def ensure_write_worker_started(self) -> None:
        """Lazy-start background worker(s) on first use or at app lifespan."""
        if not self.enabled or self._write_worker_running:
            return
        await self.start_write_workers()

    async def start_write_workers(self) -> None:
        if not self.enabled or self._write_worker_running:
            return
        self._write_queue = asyncio.Queue(maxsize=self._write_queue_size)
        self._write_worker_running = True
        self._write_workers = [
            asyncio.create_task(self._write_worker_loop(i))
            for i in range(self._write_worker_count)
        ]
        logger.info(
            "Embedding write worker started (workers=%d, queue_max=%d)",
            self._write_worker_count,
            self._write_queue_size,
        )

    async def stop_write_workers(self) -> None:
        if not self._write_worker_running:
            return
        self._write_worker_running = False
        if self._write_queue is not None:
            try:
                await asyncio.wait_for(self._write_queue.join(), timeout=30.0)
            except asyncio.TimeoutError:
                logger.warning(
                    "Embedding write queue shutdown timeout: %d jobs remain",
                    self._write_queue.qsize(),
                )
        for task in self._write_workers:
            task.cancel()
        if self._write_workers:
            await asyncio.gather(*self._write_workers, return_exceptions=True)
        self._write_workers.clear()
        self._write_queue = None
        logger.info("Embedding write worker stopped")

    async def enqueue_write(self, bucket_id: str, content: str) -> bool:
        """
        Enqueue embedding generation (non-blocking). Returns False if disabled/full.
        Caller should write the .md file before enqueueing.
        """
        if not self.enabled or not bucket_id or not content or not str(content).strip():
            return False
        await self.ensure_write_worker_started()
        if self._write_queue is None:
            return False
        job = _EmbedWriteJob(bucket_id=bucket_id, content=str(content))
        try:
            self._write_queue.put_nowait(job)
            return True
        except asyncio.QueueFull:
            logger.warning(
                "Embedding write queue full (max=%d); bucket %s needs backfill",
                self._write_queue_size,
                bucket_id,
            )
            self.needs_backfill = True
            return False

    async def _write_worker_loop(self, worker_id: int) -> None:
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
                ok = await self.generate_and_store(job.bucket_id, job.content)
                if not ok and job.retries < self._write_max_retries:
                    job.retries += 1
                    try:
                        self._write_queue.put_nowait(job)
                    except asyncio.QueueFull:
                        logger.warning(
                            "Embedding retry dropped (queue full): %s",
                            job.bucket_id,
                        )
                        self.needs_backfill = True
                elif not ok:
                    logger.warning(
                        "Embedding write failed for %s after %d retries; mark backfill",
                        job.bucket_id,
                        job.retries,
                    )
                    self.needs_backfill = True
            except Exception as e:
                logger.warning(
                    "Embedding worker %d error for %s: %s",
                    worker_id,
                    job.bucket_id,
                    e,
                )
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

    async def generate_and_store(self, bucket_id: str, content: str) -> bool:
        """
        Generate embedding for content and store in SQLite.
        为内容生成 embedding 并存入 SQLite。
        Returns True on success, False on failure.
        """
        if not self.enabled or not content or not content.strip():
            return False
        if self.client is None and not self.use_direct_http:
            # Test / offline mode: skip real generation (caller may have manually inserted synthetic vectors)
            return False

        try:
            embedding = await self._generate_embedding(content)
            if not embedding:
                return False
            self._store_embedding(bucket_id, embedding)
            return True
        except Exception as e:
            logger.warning(f"Embedding generation failed for {bucket_id}: {e}")
            return False

    async def _generate_embedding(self, text: str) -> list[float]:
        """Call API to generate embedding vector (rate-limited)."""
        async with self._api_sem:
            await asyncio.sleep(self._api_delay)
            if self.use_direct_http:
                return await self._generate_embedding_httpx(text)
            return await self._generate_embedding_openai(text)

    async def _generate_embedding_httpx(self, text: str) -> list[float]:
        """
        Ollama / local OpenAI-compatible embedding via raw HTTP.
        POST {"model": "...", "input": "..."} → data[0].embedding
        trust_env=False avoids system proxy breaking localhost.
        """
        truncated = (text or "")[:self.embedding_truncate_chars]
        if not truncated.strip():
            return []
        payload = {"model": self.model, "input": truncated}
        try:
            async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
                resp = await client.post(self._embeddings_url, json=payload)
                resp.raise_for_status()
                body = resp.json()
            data = body.get("data") or []
            if data and isinstance(data[0], dict) and data[0].get("embedding"):
                return data[0]["embedding"]
            logger.warning(
                f"Ollama embedding response missing data[0].embedding: {repr(body)[:200]}"
            )
            return []
        except Exception as e:
            logger.warning(f"Ollama embedding HTTP call failed ({self._embeddings_url}): {e}")
            return []

    async def _generate_embedding_openai(self, text: str) -> list[float]:
        """Remote OpenAI-compatible APIs (Gemini, DeepSeek, etc.)."""
        truncated = text[:self.embedding_truncate_chars]
        if self.client is None:
            return []
        try:
            response = await self.client.embeddings.create(
                model=self.model,
                input=truncated,
            )
            if response.data and len(response.data) > 0:
                return response.data[0].embedding
            return []
        except Exception as e:
            logger.warning(f"Embedding API call failed: {e}")
            return []

    def _store_embedding(self, bucket_id: str, embedding: list[float]):
        """Store embedding in SQLite and refresh metadata on first write or match."""
        from utils import now_iso
        dim = len(embedding)
        if self._stored_metadata and self._stored_metadata["dimension"] != dim:
            logger.warning(
                "Embedding dimension %d does not match stored metadata dimension %d "
                "(model=%r); run backfill_embeddings.py --rebuild",
                dim,
                self._stored_metadata["dimension"],
                self.model,
            )
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO embeddings (bucket_id, embedding, updated_at) VALUES (?, ?, ?)",
                (bucket_id, json.dumps(embedding), now_iso()),
            )
            conn.commit()
        if self._stored_metadata is None or (
            self._stored_metadata["model_name"] == self.model
            and self._stored_metadata["dimension"] == dim
        ):
            self._write_embedding_metadata(self.model, dim)

    def delete_embedding(self, bucket_id: str):
        """Remove embedding when bucket is deleted."""
        with self._conn() as conn:
            conn.execute("DELETE FROM embeddings WHERE bucket_id = ?", (bucket_id,))
            conn.commit()

    async def get_embedding(self, bucket_id: str) -> list[float] | None:
        """Retrieve stored embedding for a bucket. Returns None if not found."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT embedding FROM embeddings WHERE bucket_id = ?", (bucket_id,)
            ).fetchone()
        if row:
            try:
                return json.loads(row[0])
            except json.JSONDecodeError:
                return None
        return None

    async def search_similar(
        self, query: str, top_k: int = 10, min_cosine: float = 0.0
    ) -> list[tuple[str, float]]:
        """
        Search for buckets similar to query text.
        Returns list of (bucket_id, similarity_score) sorted by score desc.
        搜索与查询文本相似的桶。返回 (bucket_id, 相似度分数) 列表。
        """
        if not self.enabled:
            return []

        try:
            query_embedding = await self._generate_embedding(query)
            if not query_embedding:
                return []
        except Exception as e:
            logger.warning(f"Query embedding failed: {e}")
            return []

        return await self.search_by_vector(
            query_embedding, top_k=top_k, min_cosine=min_cosine
        )

    async def search_by_vector(
        self, vector: list[float], top_k: int = 10, min_cosine: float = 0.0
    ) -> list[tuple[str, float]]:
        """
        Search for buckets similar to a pre-computed embedding vector (e.g. synthetic wander vector).
        Filters results with sim >= min_cosine (if >0), returns top_k highest.
        Used by Phase 4 topic_mixer for vector roaming without text query.
        返回与给定向量最相似的桶（支持直接向量检索，用于 wander 合成向量）。
        """
        if not self.enabled or not vector:
            return []

        # Load all embeddings from SQLite (sync ok, called from async contexts)
        with self._conn() as conn:
            rows = conn.execute("SELECT bucket_id, embedding FROM embeddings").fetchall()

        if not rows:
            return []

        results = []
        for bucket_id, emb_json in rows:
            try:
                stored_embedding = json.loads(emb_json)
                sim = self._cosine_similarity(vector, stored_embedding)
                if sim >= min_cosine:
                    results.append((bucket_id, sim))
            except (json.JSONDecodeError, Exception):
                continue

        results.sort(key=lambda x: x[1], reverse=True)
        return results[:top_k]

    @staticmethod
    def _cosine_similarity(a: list[float], b: list[float]) -> float:
        """Calculate cosine similarity between two vectors."""
        if len(a) != len(b) or not a:
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)
