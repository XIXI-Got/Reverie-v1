# ============================================================
# Module: Bucket Metadata Index (bucket_meta_index.py)
# SQLite cache of bucket frontmatter for fast listing/pagination.
# ============================================================

from __future__ import annotations

import json
import logging
import os
import sqlite3
from typing import Callable, Optional

logger = logging.getLogger("ember.bucket_meta")


class BucketMetaIndex:
    """Persistent SQLite index of bucket frontmatter summaries."""

    def __init__(self, buckets_dir: str, archive_dir: str):
        self.buckets_dir = buckets_dir
        self.archive_dir = os.path.normpath(archive_dir)
        self.db_path = os.path.join(buckets_dir, "bucket_meta.db")
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        os.makedirs(self.buckets_dir, exist_ok=True)
        conn = self._connect()
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bucket_meta (
                bucket_id TEXT PRIMARY KEY,
                file_path TEXT NOT NULL,
                file_mtime REAL NOT NULL,
                is_archived INTEGER NOT NULL DEFAULT 0,
                name TEXT,
                domain_json TEXT NOT NULL DEFAULT '[]',
                tags_json TEXT NOT NULL DEFAULT '[]',
                type TEXT NOT NULL DEFAULT 'dynamic',
                created TEXT,
                last_active TEXT,
                importance INTEGER DEFAULT 5,
                valence REAL DEFAULT 0.5,
                arousal REAL DEFAULT 0.3,
                activation_count REAL DEFAULT 0,
                pinned INTEGER DEFAULT 0,
                protected INTEGER DEFAULT 0,
                resolved INTEGER DEFAULT 0,
                digested INTEGER DEFAULT 0,
                custom_scores_json TEXT NOT NULL DEFAULT '{}',
                parent_id TEXT,
                chunk_index INTEGER,
                chunk_count INTEGER,
                source TEXT,
                mode TEXT,
                created_tick INTEGER,
                last_active_tick INTEGER,
                ref TEXT,
                schema_version TEXT,
                project_id TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS index_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_bucket_meta_type ON bucket_meta(type)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_bucket_meta_created ON bucket_meta(created)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_bucket_meta_last_active ON bucket_meta(last_active)"
        )
        self._migrate_schema(conn)
        conn.close()

    def _migrate_schema(self, conn: sqlite3.Connection) -> None:
        """Add columns introduced after initial schema (idempotent)."""
        cols = {
            row[1] for row in conn.execute("PRAGMA table_info(bucket_meta)").fetchall()
        }
        if "project_id" not in cols:
            conn.execute(
                "ALTER TABLE bucket_meta ADD COLUMN project_id TEXT NOT NULL DEFAULT ''"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_bucket_meta_project_id ON bucket_meta(project_id)"
        )
        conn.commit()

    @staticmethod
    def _json_dump(value) -> str:
        return json.dumps(value if value is not None else [], ensure_ascii=False)

    @staticmethod
    def _json_load(value: str | None, default):
        if not value:
            return default() if callable(default) else default
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return default() if callable(default) else default

    def _is_archived_path(self, file_path: str) -> bool:
        try:
            return os.path.commonpath(
                [os.path.normpath(file_path), self.archive_dir]
            ) == self.archive_dir
        except ValueError:
            return False

    def upsert_bucket(
        self,
        bucket: dict,
        *,
        ensure_custom_scores: Callable[[dict | None], dict] | None = None,
    ) -> None:
        """Upsert one light bucket dict (as returned by _load_bucket_light)."""
        bucket_id = bucket.get("id")
        file_path = str(bucket.get("path") or "")
        if not bucket_id or not file_path:
            return

        meta = dict(bucket.get("metadata") or {})
        is_child = (
            meta.get("type") == "chunk"
            and int(meta.get("chunk_index", 0) or 0) > 0
        )
        if ensure_custom_scores and not is_child:
            meta["custom_scores"] = ensure_custom_scores(meta.get("custom_scores"))

        try:
            file_mtime = os.path.getmtime(file_path)
        except OSError:
            file_mtime = 0.0

        conn = self._connect()
        conn.execute(
            """
            INSERT INTO bucket_meta (
                bucket_id, file_path, file_mtime, is_archived, name,
                domain_json, tags_json, type, created, last_active,
                importance, valence, arousal, activation_count,
                pinned, protected, resolved, digested, custom_scores_json,
                parent_id, chunk_index, chunk_count, source, mode,
                created_tick, last_active_tick, ref, schema_version,
                project_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(bucket_id) DO UPDATE SET
                file_path=excluded.file_path,
                file_mtime=excluded.file_mtime,
                is_archived=excluded.is_archived,
                name=excluded.name,
                domain_json=excluded.domain_json,
                tags_json=excluded.tags_json,
                type=excluded.type,
                created=excluded.created,
                last_active=excluded.last_active,
                importance=excluded.importance,
                valence=excluded.valence,
                arousal=excluded.arousal,
                activation_count=excluded.activation_count,
                pinned=excluded.pinned,
                protected=excluded.protected,
                resolved=excluded.resolved,
                digested=excluded.digested,
                custom_scores_json=excluded.custom_scores_json,
                parent_id=excluded.parent_id,
                chunk_index=excluded.chunk_index,
                chunk_count=excluded.chunk_count,
                source=excluded.source,
                mode=excluded.mode,
                created_tick=excluded.created_tick,
                last_active_tick=excluded.last_active_tick,
                ref=excluded.ref,
                schema_version=excluded.schema_version,
                project_id=excluded.project_id
            """,
            (
                str(bucket_id),
                file_path,
                float(file_mtime),
                1 if self._is_archived_path(file_path) else 0,
                meta.get("name"),
                self._json_dump(meta.get("domain") or []),
                self._json_dump(meta.get("tags") or []),
                str(meta.get("type", "dynamic")),
                meta.get("created"),
                meta.get("last_active"),
                int(meta.get("importance", 5) or 5),
                float(meta.get("valence", 0.5) or 0.5),
                float(meta.get("arousal", 0.3) or 0.3),
                float(meta.get("activation_count", 0) or 0),
                1 if meta.get("pinned") else 0,
                1 if meta.get("protected") else 0,
                1 if meta.get("resolved") else 0,
                1 if meta.get("digested") else 0,
                self._json_dump(meta.get("custom_scores") or {}),
                meta.get("parent_id"),
                meta.get("chunk_index"),
                meta.get("chunk_count"),
                meta.get("source"),
                meta.get("mode"),
                meta.get("created_tick"),
                meta.get("last_active_tick"),
                meta.get("ref"),
                meta.get("schema_version"),
                str(meta.get("project_id") or ""),
            ),
        )
        conn.execute(
            "INSERT OR REPLACE INTO index_state (key, value) VALUES ('row_count', ?)",
            (str(conn.execute("SELECT COUNT(*) FROM bucket_meta").fetchone()[0]),),
        )
        conn.commit()
        conn.close()

    def delete(self, bucket_id: str) -> None:
        if not bucket_id:
            return
        conn = self._connect()
        conn.execute("DELETE FROM bucket_meta WHERE bucket_id = ?", (str(bucket_id),))
        conn.execute(
            "INSERT OR REPLACE INTO index_state (key, value) VALUES ('row_count', ?)",
            (str(conn.execute("SELECT COUNT(*) FROM bucket_meta").fetchone()[0]),),
        )
        conn.commit()
        conn.close()

    def is_stale(
        self, file_paths: list[str], *, include_archive: bool = False
    ) -> bool:
        """True when index row set or mtimes disagree with vault files (stat-only)."""
        if not os.path.exists(self.db_path):
            return True

        conn = self._connect()
        if include_archive:
            rows = conn.execute(
                "SELECT file_path, file_mtime FROM bucket_meta"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT file_path, file_mtime FROM bucket_meta WHERE is_archived = 0"
            ).fetchall()
        conn.close()

        if len(rows) != len(file_paths):
            return True

        path_set = {os.path.normpath(str(p)) for p in file_paths}
        indexed_paths = {os.path.normpath(str(row["file_path"])) for row in rows}
        if indexed_paths != path_set:
            return True

        indexed_by_path = {
            os.path.normpath(str(row["file_path"])): float(row["file_mtime"])
            for row in rows
        }
        for fp in path_set:
            try:
                if abs(os.path.getmtime(fp) - indexed_by_path[fp]) > 0.001:
                    return True
            except OSError:
                return True
        return False

    def list_entries(self, *, include_archive: bool = False) -> list[dict]:
        conn = self._connect()
        if include_archive:
            rows = conn.execute("SELECT * FROM bucket_meta").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM bucket_meta WHERE is_archived = 0"
            ).fetchall()
        conn.close()
        return [self._row_to_bucket(row) for row in rows]

    def list_entries_by_project_id(
        self, project_id: str, *, include_archive: bool = False
    ) -> list[dict]:
        """Return light bucket entries for one project via idx_bucket_meta_project_id."""
        norm_pid = (project_id or "").strip().lower()
        if not norm_pid:
            return self.list_entries(include_archive=include_archive)
        conn = self._connect()
        if include_archive:
            rows = conn.execute(
                "SELECT * FROM bucket_meta WHERE project_id = ?",
                (norm_pid,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM bucket_meta WHERE project_id = ? AND is_archived = 0",
                (norm_pid,),
            ).fetchall()
        conn.close()
        return [self._row_to_bucket(row) for row in rows]

    def row_count(self, *, include_archive: bool = False) -> int:
        conn = self._connect()
        if include_archive:
            row = conn.execute("SELECT COUNT(*) AS c FROM bucket_meta").fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM bucket_meta WHERE is_archived = 0"
            ).fetchone()
        conn.close()
        return int(row["c"]) if row else 0

    def _row_to_bucket(self, row: sqlite3.Row) -> dict:
        meta = {
            "id": row["bucket_id"],
            "name": row["name"],
            "domain": self._json_load(row["domain_json"], list),
            "tags": self._json_load(row["tags_json"], list),
            "type": row["type"] or "dynamic",
            "created": row["created"],
            "last_active": row["last_active"],
            "importance": row["importance"],
            "valence": row["valence"],
            "arousal": row["arousal"],
            "activation_count": row["activation_count"],
            "pinned": bool(row["pinned"]),
            "protected": bool(row["protected"]),
            "resolved": bool(row["resolved"]),
            "digested": bool(row["digested"]),
            "schema_version": row["schema_version"],
        }
        custom_scores = self._json_load(row["custom_scores_json"], dict)
        is_child = (
            meta.get("type") == "chunk"
            and int(meta.get("chunk_index", 0) or 0) > 0
        )
        if not is_child and custom_scores:
            meta["custom_scores"] = custom_scores
        elif not is_child:
            meta["custom_scores"] = custom_scores or {}

        for optional_key, col in (
            ("parent_id", "parent_id"),
            ("chunk_index", "chunk_index"),
            ("chunk_count", "chunk_count"),
            ("source", "source"),
            ("mode", "mode"),
            ("created_tick", "created_tick"),
            ("last_active_tick", "last_active_tick"),
            ("ref", "ref"),
            ("project_id", "project_id"),
        ):
            val = row[col]
            if val is not None and val != "":
                meta[optional_key] = val

        return {
            "id": row["bucket_id"],
            "metadata": meta,
            "content": "",
            "path": str(row["file_path"]),
        }

    def rebuild(self, entries: list[dict]) -> int:
        """Replace index contents from pre-loaded light bucket entries."""
        conn = self._connect()
        conn.execute("DELETE FROM bucket_meta")
        count = 0
        for bucket in entries:
            bucket_id = bucket.get("id")
            file_path = str(bucket.get("path") or "")
            if not bucket_id or not file_path:
                continue
            meta = dict(bucket.get("metadata") or {})
            try:
                file_mtime = os.path.getmtime(file_path)
            except OSError:
                file_mtime = 0.0
            conn.execute(
                """
                INSERT INTO bucket_meta (
                    bucket_id, file_path, file_mtime, is_archived, name,
                    domain_json, tags_json, type, created, last_active,
                    importance, valence, arousal, activation_count,
                    pinned, protected, resolved, digested, custom_scores_json,
                    parent_id, chunk_index, chunk_count, source, mode,
                    created_tick, last_active_tick, ref, schema_version,
                    project_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(bucket_id),
                    file_path,
                    float(file_mtime),
                    1 if self._is_archived_path(file_path) else 0,
                    meta.get("name"),
                    self._json_dump(meta.get("domain") or []),
                    self._json_dump(meta.get("tags") or []),
                    str(meta.get("type", "dynamic")),
                    meta.get("created"),
                    meta.get("last_active"),
                    int(meta.get("importance", 5) or 5),
                    float(meta.get("valence", 0.5) or 0.5),
                    float(meta.get("arousal", 0.3) or 0.3),
                    float(meta.get("activation_count", 0) or 0),
                    1 if meta.get("pinned") else 0,
                    1 if meta.get("protected") else 0,
                    1 if meta.get("resolved") else 0,
                    1 if meta.get("digested") else 0,
                    self._json_dump(meta.get("custom_scores") or {}),
                    meta.get("parent_id"),
                    meta.get("chunk_index"),
                    meta.get("chunk_count"),
                    meta.get("source"),
                    meta.get("mode"),
                    meta.get("created_tick"),
                    meta.get("last_active_tick"),
                    meta.get("ref"),
                    meta.get("schema_version"),
                    str(meta.get("project_id") or ""),
                ),
            )
            count += 1
        conn.execute(
            "INSERT OR REPLACE INTO index_state (key, value) VALUES ('row_count', ?)",
            (str(count),),
        )
        conn.commit()
        conn.close()
        logger.info("Rebuilt bucket_meta index: %d rows", count)
        return count
