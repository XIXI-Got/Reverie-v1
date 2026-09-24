# Isolated memory lab: a disposable buckets_dir for retrieval / surfacing tests.
# Never point this at the live store (core/buckets). Wipe requires .ember_lab.
from __future__ import annotations

import glob
import json
import os
import shutil
import sqlite3
from typing import Any

MARKER_NAME = ".ember_lab"
LAB_DIRNAME = "data-memory-lab"
LAB_QA_DIRNAME = "data-memory-lab-qa"
TOPIC_LAB_DIRNAME = "data-memory-topic"
TOPIC_LAB_V2_DIRNAME = "data-memory-topic-v2"
LEGACY_INJECT_DIRNAME = "data-corpus-qa-buckets"
TEST_LOOP_MARKERS = ("test_loop", "test_co", "__debug_repro__")

_JSON_SUBDIRS = ("cards", "chains", "labels", "groups")
_MD_SUBDIRS = ("permanent", "dynamic", "archive", "feel", "knowledge")
_DB_NAMES = (
    "embeddings.db",
    "ember_embeddings.db",
    "bucket_meta.db",
)
_EXTRA_FILES = (
    ".conversations.json",
    ".dashboard_sessions.json",
    ".engagement_stats.json",
    ".integrity_log.jsonl",
    ".subjective_state.json",
)
_KEEP_NAMES = {MARKER_NAME, ".gitignore"}


def project_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_lab_dir() -> str:
    return os.path.join(project_root(), "test", LAB_DIRNAME)


def lab_qa_dir() -> str:
    return os.path.join(project_root(), "test", LAB_QA_DIRNAME)


def topic_lab_dir() -> str:
    return os.path.join(project_root(), "test", TOPIC_LAB_DIRNAME)


def topic_lab_v2_dir() -> str:
    return os.path.join(project_root(), "test", TOPIC_LAB_V2_DIRNAME)


def topic_lab_variant_dir(suffix: str) -> str:
    """Derived topic lab dir for A/B slicing experiments (keeps baseline intact).

    e.g. topic_lab_variant_dir("coarse363") -> .../test/data-memory-topic-coarse363
    """
    safe = (suffix or "").strip().strip("-").replace("/", "_").replace("\\", "_")
    if not safe:
        raise ValueError("topic lab variant suffix must not be empty")
    return os.path.join(project_root(), "test", f"data-memory-topic-{safe}")


def marker_path(buckets_dir: str) -> str:
    return os.path.join(buckets_dir, MARKER_NAME)


def is_lab_store(config_or_dir: dict | str | None) -> bool:
    if isinstance(config_or_dir, dict):
        if config_or_dir.get("lab_store"):
            return True
        buckets_dir = str(config_or_dir.get("buckets_dir") or "")
    else:
        buckets_dir = str(config_or_dir or "")
    if not buckets_dir:
        return False
    if os.environ.get("EMBER_LAB_STORE", "").strip().lower() in ("1", "true", "yes", "on"):
        # Only honor the env flag when the resolved dir is actually a lab path.
        if _is_allowed_lab_path(buckets_dir) or os.path.isfile(marker_path(buckets_dir)):
            return True
    return os.path.isfile(marker_path(buckets_dir))


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path)).replace("\\", "/")


def _is_under_test(path: str) -> bool:
    parts = _norm(path).split("/")
    return "test" in parts


def _is_allowed_lab_path(path: str) -> bool:
    name = os.path.basename(os.path.abspath(path))
    if not _is_under_test(path):
        return False
    if name in {
        LAB_DIRNAME,
        LAB_QA_DIRNAME,
        TOPIC_LAB_DIRNAME,
        TOPIC_LAB_V2_DIRNAME,
        LEGACY_INJECT_DIRNAME,
    }:
        return True
    # Allow derived lab variants for A/B slicing experiments
    # (e.g. data-memory-lab-qa-fine, data-memory-topic-coarse363).
    return name.startswith(LAB_QA_DIRNAME + "-") or name.startswith("data-memory-topic-")


def ensure_lab_dir(buckets_dir: str | None = None) -> str:
    path = os.path.abspath(buckets_dir or default_lab_dir())
    if not _is_allowed_lab_path(path):
        raise ValueError(f"refusing to mark non-lab path as lab store: {path}")
    os.makedirs(path, exist_ok=True)
    gi = os.path.join(path, ".gitignore")
    if not os.path.isfile(gi):
        with open(gi, "w", encoding="utf-8") as f:
            f.write("*\n!.gitignore\n!.ember_lab\n")
    meta = {
        "kind": "ember-memory-lab",
        "wipe_safe": True,
        "note": "Isolated store for memory-function tests. Not real user memory.",
    }
    with open(marker_path(path), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return path


def _assert_wipe_allowed(buckets_dir: str) -> str:
    path = os.path.abspath(buckets_dir)
    if not _is_allowed_lab_path(path):
        raise ValueError(f"wipe refused: {path} is not an Ember test lab directory")
    if not os.path.isfile(marker_path(path)) and os.path.basename(path) != LEGACY_INJECT_DIRNAME:
        raise ValueError(f"wipe refused: missing {MARKER_NAME} in {path}")
    return path


def _rm_file(path: str) -> bool:
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def _rm_tree(path: str) -> bool:
    if not os.path.isdir(path):
        return False
    shutil.rmtree(path, ignore_errors=True)
    return not os.path.isdir(path)


def wipe_lab_store(buckets_dir: str) -> dict[str, Any]:
    """Delete all memory artifacts in a lab buckets_dir. Live store is refused."""
    path = _assert_wipe_allowed(buckets_dir)
    deleted_files = 0
    deleted_dirs = 0

    for sub in _JSON_SUBDIRS + _MD_SUBDIRS:
        d = os.path.join(path, sub)
        if not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            for fn in files:
                if _rm_file(os.path.join(root, fn)):
                    deleted_files += 1
        if _rm_tree(d):
            deleted_dirs += 1

    for extra in ("derived", "projects", "chat_attachments"):
        d = os.path.join(path, extra)
        if os.path.isdir(d):
            n = sum(len(files) for _r, _d, files in os.walk(d))
            if _rm_tree(d):
                deleted_files += n
                deleted_dirs += 1

    for name in _DB_NAMES:
        base = os.path.join(path, name)
        for suffix in ("", "-wal", "-shm", "-journal"):
            fp = base + suffix
            if os.path.isfile(fp) and _rm_file(fp):
                deleted_files += 1

    for name in _EXTRA_FILES:
        fp = os.path.join(path, name)
        if os.path.isfile(fp) and _rm_file(fp):
            deleted_files += 1

    # leftover json locks / tmp
    for pattern in ("*.json.lock", "*.json.tmp"):
        for fp in glob.glob(os.path.join(path, pattern)):
            if _rm_file(fp):
                deleted_files += 1

    if os.path.basename(path) in {LAB_DIRNAME, TOPIC_LAB_DIRNAME, TOPIC_LAB_V2_DIRNAME}:
        ensure_lab_dir(path)
    return {
        "status": "wiped",
        "buckets_dir": path,
        "deleted_files": deleted_files,
        "deleted_dirs": deleted_dirs,
    }


def lab_status(buckets_dir: str) -> dict[str, Any]:
    path = os.path.abspath(buckets_dir)
    cards_dir = os.path.join(path, "cards")
    chains_dir = os.path.join(path, "chains")
    card_n = 0
    chain_n = 0
    if os.path.isdir(cards_dir):
        card_n = len([fn for fn in os.listdir(cards_dir) if fn.endswith(".json")])
    if os.path.isdir(chains_dir):
        chain_n = len([fn for fn in os.listdir(chains_dir) if fn.endswith(".json")])
    md_n = 0
    for sub in _MD_SUBDIRS:
        d = os.path.join(path, sub)
        if os.path.isdir(d):
            for _r, _ds, files in os.walk(d):
                md_n += sum(1 for fn in files if fn.endswith(".md"))
    return {
        "lab_store": is_lab_store(path),
        "buckets_dir": path,
        "marker": os.path.isfile(marker_path(path)),
        "card_count": card_n,
        "chain_count": chain_n,
        "bucket_md_count": md_n,
    }


def _frontmatter_blob(path: str, limit: int = 800) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def _is_test_loop_md(path: str) -> bool:
    blob = _frontmatter_blob(path)
    low = blob.lower()
    return any(m in low for m in TEST_LOOP_MARKERS)


def _collect_md_ids(path: str) -> set[str]:
    ids: set[str] = set()
    stem = os.path.splitext(os.path.basename(path))[0]
    if "_" in stem:
        ids.add(stem.rsplit("_", 1)[-1])
    blob = _frontmatter_blob(path, 400)
    for line in blob.splitlines():
        if line.startswith("id:"):
            ids.add(line.split(":", 1)[1].strip().strip("'\""))
            break
    return {x for x in ids if x}


def _delete_embedding_ids(buckets_dir: str, ids: set[str]) -> int:
    if not ids:
        return 0
    removed = 0
    db = os.path.join(buckets_dir, "embeddings.db")
    if os.path.isfile(db):
        conn = sqlite3.connect(db)
        try:
            placeholders = ",".join("?" * len(ids))
            cur = conn.execute(
                f"DELETE FROM embeddings WHERE bucket_id IN ({placeholders})",
                tuple(ids),
            )
            removed += cur.rowcount or 0
            conn.commit()
            conn.execute("VACUUM")
        except sqlite3.Error:
            pass
        finally:
            conn.close()
    ember = os.path.join(buckets_dir, "ember_embeddings.db")
    if os.path.isfile(ember):
        conn = sqlite3.connect(ember)
        try:
            placeholders = ",".join("?" * len(ids))
            cur = conn.execute(
                f"DELETE FROM ember_embeddings WHERE item_id IN ({placeholders})",
                tuple(ids),
            )
            removed += cur.rowcount or 0
            conn.commit()
        except sqlite3.Error:
            pass
        finally:
            conn.close()
    return removed


def clean_test_loop_residue(buckets_dir: str) -> dict[str, Any]:
    """Remove test_loop / debug harness leftovers from a live store. Does not wipe imports."""
    path = os.path.abspath(buckets_dir)
    if is_lab_store(path) or _is_allowed_lab_path(path):
        raise ValueError("use wipe_lab_store for the test lab, not clean_test_loop_residue")
    deleted_md = 0
    ids: set[str] = set()
    for sub in _MD_SUBDIRS:
        d = os.path.join(path, sub)
        if not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            for fn in files:
                if not fn.endswith(".md"):
                    continue
                fp = os.path.join(root, fn)
                if _is_test_loop_md(fp):
                    ids |= _collect_md_ids(fp)
                    if _rm_file(fp):
                        deleted_md += 1

    debug_chains = 0
    chains_dir = os.path.join(path, "chains")
    if os.path.isdir(chains_dir):
        for fn in os.listdir(chains_dir):
            if not fn.endswith(".json"):
                continue
            fp = os.path.join(chains_dir, fn)
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    title = str((json.load(f) or {}).get("title") or "")
            except (OSError, json.JSONDecodeError):
                continue
            if "__debug_repro__" in title:
                if _rm_file(fp):
                    debug_chains += 1

    test_group = os.path.join(path, "groups", "mg_test.json")
    deleted_group = False
    if os.path.isfile(test_group) and _rm_file(test_group):
        deleted_group = True

    embedding_rows = _delete_embedding_ids(path, ids)
    embedding_rows += _delete_orphan_bucket_embeddings(path)
    return {
        "status": "cleaned",
        "buckets_dir": path,
        "deleted_md": deleted_md,
        "deleted_debug_chains": debug_chains,
        "deleted_test_group": deleted_group,
        "embedding_rows_removed": embedding_rows,
    }


def _iter_existing_bucket_ids(buckets_dir: str) -> set[str]:
    ids: set[str] = set()
    for sub in _MD_SUBDIRS:
        d = os.path.join(buckets_dir, sub)
        if not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            for fn in files:
                if fn.endswith(".md"):
                    ids |= _collect_md_ids(os.path.join(root, fn))
    return ids


def _delete_orphan_bucket_embeddings(buckets_dir: str) -> int:
    db = os.path.join(buckets_dir, "embeddings.db")
    if not os.path.isfile(db):
        return 0
    keep = _iter_existing_bucket_ids(buckets_dir)
    conn = sqlite3.connect(db)
    removed = 0
    try:
        rows = [r[0] for r in conn.execute("SELECT bucket_id FROM embeddings")]
        orphans = [bid for bid in rows if bid not in keep]
        if orphans:
            # chunk to stay under sqlite variable limits
            for i in range(0, len(orphans), 400):
                chunk = orphans[i : i + 400]
                placeholders = ",".join("?" * len(chunk))
                cur = conn.execute(
                    f"DELETE FROM embeddings WHERE bucket_id IN ({placeholders})",
                    tuple(chunk),
                )
                removed += cur.rowcount or 0
            conn.commit()
            conn.execute("VACUUM")
    except sqlite3.Error:
        pass
    finally:
        conn.close()
    return removed
