"""Unit tests for embedding_metadata validation in EmbeddingEngine."""

from __future__ import annotations

import json
import sqlite3

import pytest

from embedding_engine import EmbeddingEngine


def _make_config(tmp_path, model: str = "test-model", dimension: int | None = None):
    buckets_dir = str(tmp_path / "buckets")
    cfg = {
        "buckets_dir": buckets_dir,
        "embedding": {
            "enabled": False,
            "api_key": "",
            "model": model,
        },
    }
    if dimension is not None:
        cfg["embedding"]["dimension"] = dimension
    return cfg


def _seed_legacy_db(db_path: str, vector: list[float], bucket_id: str = "bucket-1"):
    """Pre-T13 database: embeddings only, no metadata table."""
    import os
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS embeddings (
            bucket_id TEXT PRIMARY KEY,
            embedding TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT OR REPLACE INTO embeddings (bucket_id, embedding, updated_at) VALUES (?, ?, ?)",
        (bucket_id, json.dumps(vector), "2020-01-01T00:00:00"),
    )
    conn.commit()
    conn.close()


def _write_metadata(db_path: str, model_name: str, dimension: int):
    import os
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS embedding_metadata (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            model_name TEXT NOT NULL,
            dimension INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO embedding_metadata (id, model_name, dimension, created_at)
        VALUES (1, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            model_name = excluded.model_name,
            dimension = excluded.dimension,
            created_at = excluded.created_at
        """,
        (model_name, dimension, "2020-01-01T00:00:00"),
    )
    conn.commit()
    conn.close()


def test_empty_db_no_flags(tmp_path):
    engine = EmbeddingEngine(_make_config(tmp_path))
    assert engine.metadata_missing is False
    assert engine.metadata_mismatch is False
    assert engine.needs_backfill is False


def test_legacy_db_without_metadata_sets_needs_backfill(tmp_path, caplog):
    cfg = _make_config(tmp_path, model="current-model")
    db_path = f"{cfg['buckets_dir']}/embeddings.db"
    _seed_legacy_db(db_path, [0.1, 0.2, 0.3])

    with caplog.at_level("WARNING"):
        engine = EmbeddingEngine(cfg)

    assert engine.metadata_missing is True
    assert engine.needs_backfill is True
    assert "no model metadata" in caplog.text


def test_model_mismatch_sets_needs_backfill(tmp_path, caplog):
    cfg = _make_config(tmp_path, model="new-model")
    db_path = f"{cfg['buckets_dir']}/embeddings.db"
    _seed_legacy_db(db_path, [0.1, 0.2])
    _write_metadata(db_path, "old-model", 2)

    with caplog.at_level("WARNING"):
        engine = EmbeddingEngine(cfg)

    assert engine.metadata_mismatch is True
    assert engine.needs_backfill is True
    assert "model mismatch" in caplog.text.lower()


def test_matching_metadata_clears_flags(tmp_path):
    cfg = _make_config(tmp_path, model="stable-model", dimension=4)
    db_path = f"{cfg['buckets_dir']}/embeddings.db"
    _seed_legacy_db(db_path, [0.0, 0.0, 0.0, 1.0])
    _write_metadata(db_path, "stable-model", 4)

    engine = EmbeddingEngine(cfg)

    assert engine.metadata_missing is False
    assert engine.metadata_mismatch is False
    assert engine.needs_backfill is False


def test_store_embedding_writes_metadata_on_first_run(tmp_path):
    cfg = _make_config(tmp_path, model="write-model")
    engine = EmbeddingEngine(cfg)
    engine._store_embedding("b1", [0.5, 0.5, 0.5])

    meta = engine._read_embedding_metadata()
    assert meta is not None
    assert meta["model_name"] == "write-model"
    assert meta["dimension"] == 3
    assert engine.needs_backfill is False


def test_save_embedding_metadata_after_backfill(tmp_path):
    cfg = _make_config(tmp_path, model="backfill-model")
    engine = EmbeddingEngine(cfg)
    engine.save_embedding_metadata(8)

    meta = engine._read_embedding_metadata()
    assert meta["model_name"] == "backfill-model"
    assert meta["dimension"] == 8
    assert engine.needs_backfill is False
