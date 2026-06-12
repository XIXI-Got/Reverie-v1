#!/usr/bin/env python3
"""
Reverie Phase 1 — v1 to x-1.0 Migration Tool (with custom_scores backfill)

Scans a buckets directory (or config buckets_dir), finds legacy Markdown buckets
(missing schema_version or not "x-1.0"), backfills:

  - schema_version: "x-1.0"
  - custom_scores: {interest, inspiration, openness, certainty, novelty, source_type}
    with safe defaults (legacy want_to_discuss→inspiration, personal_relevance→openness)

Supports --dry-run (print only, no writes).

Usage:
    python migrate_v1.py --dry-run
    python migrate_v1.py --config /path/to/config.yaml
    python migrate_v1.py --buckets-dir ./my-test-vault --dry-run

Exit codes: 0 success, 1 had errors.
"""
import argparse
import os
import sys
from pathlib import Path
from datetime import datetime

try:
    import yaml
    import frontmatter
except ImportError as e:
    print(f"ERROR: Missing dependency: {e}")
    print("Run: pip install pyyaml python-frontmatter")
    sys.exit(2)


def load_config_simple(config_path: str | None) -> dict:
    """Minimal config loader (re-uses logic from utils without importing full app)."""
    defaults = {
        "buckets_dir": os.path.join(os.path.dirname(os.path.abspath(__file__)), "buckets"),
    }
    if config_path is None:
        config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.yaml")
    cfg = defaults.copy()
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                file_cfg = yaml.safe_load(f) or {}
            if isinstance(file_cfg, dict):
                if "buckets_dir" in file_cfg and file_cfg["buckets_dir"]:
                    cfg["buckets_dir"] = file_cfg["buckets_dir"]
        except Exception as ex:
            print(f"[WARN] Failed to parse config {config_path}: {ex}")
    # Env override
    from env_config import get_env
    env_dir = get_env("REVERIE_BUCKETS_DIR")
    if env_dir:
        cfg["buckets_dir"] = env_dir
    return cfg


def ensure_custom_scores_defaults(cs: dict | None) -> dict:
    """Same defaults logic as bucket_manager._ensure_custom_scores_defaults (Phase 1 spec)."""
    if not isinstance(cs, dict):
        cs = {}
    if "inspiration" not in cs and cs.get("want_to_discuss") is not None:
        cs["inspiration"] = cs["want_to_discuss"]
    if "openness" not in cs and cs.get("personal_relevance") is not None:
        cs["openness"] = cs["personal_relevance"]
    defaults = {
        "interest": 0.5,
        "inspiration": 0.5,
        "openness": 0.5,
        "certainty": 0.5,
        "novelty": 0.5,
        "source_type": "legacy",
    }
    result = {}
    for k, dv in defaults.items():
        if k not in cs:
            result[k] = dv
        else:
            v = cs[k]
            if k == "source_type":
                result[k] = str(v) if v else "legacy"
            else:
                try:
                    result[k] = max(0.0, min(1.0, float(v)))
                except (TypeError, ValueError):
                    result[k] = dv
    return result


def is_legacy_bucket(meta: dict) -> bool:
    """Return True if this bucket needs migration (no x-1.0 schema_version)."""
    ver = meta.get("schema_version")
    if ver is None:
        return True
    if str(ver).strip().lower() != "x-1.0":
        return True
    # Also treat missing custom_scores as needing touch (for full x-1.1 compliance)
    if "custom_scores" not in meta or not isinstance(meta.get("custom_scores"), dict):
        return True
    return False


def migrate_file(file_path: Path, dry_run: bool) -> tuple[bool, str]:
    """Process one .md file. Returns (changed, message)."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            text = f.read()
        post = frontmatter.loads(text)
        meta = dict(post.metadata)

        if not is_legacy_bucket(meta):
            return False, "up-to-date"

        # Build backfill
        old_ver = meta.get("schema_version", "<missing>")
        had_cs = "custom_scores" in meta and isinstance(meta.get("custom_scores"), dict)

        new_cs = ensure_custom_scores_defaults(meta.get("custom_scores"))
        post["schema_version"] = "x-1.0"
        post["custom_scores"] = new_cs

        # Also ensure last_decay etc if completely missing (gentle)
        if "last_decay" not in post:
            post["last_decay"] = datetime.now().isoformat(timespec="seconds")

        msg = f"legacy (ver={old_ver}, had_custom_scores={had_cs}) → x-1.0 + full custom_scores"

        if dry_run:
            return True, f"[DRY] {msg}"
        else:
            # Write back atomically-ish
            tmp = file_path.with_suffix(".md.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(frontmatter.dumps(post))
            os.replace(tmp, file_path)  # atomic on same filesystem
            return True, msg

    except Exception as ex:
        return False, f"ERROR: {ex}"


def main():
    parser = argparse.ArgumentParser(
        description="Reverie Phase 1 Migration: v1 → x-1.0 + custom_scores backfill"
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="Only print what would change, do not write files")
    parser.add_argument("--config", default=None,
                        help="Path to config.yaml (defaults to ./config.yaml)")
    parser.add_argument("--buckets-dir", default=None,
                        help="Override buckets directory (takes precedence over config)")
    parser.add_argument("--include-archive", action="store_true",
                        help="Also scan archive/ (default: only permanent/dynamic/feel)")
    args = parser.parse_args()

    cfg = load_config_simple(args.config)
    buckets_dir = args.buckets_dir or cfg["buckets_dir"]

    if not os.path.isdir(buckets_dir):
        print(f"[ERROR] Buckets directory does not exist: {buckets_dir}")
        sys.exit(1)

    print("=" * 70)
    print("Reverie Phase 1 Migration Tool (v1 → x-1.0 + custom_scores)")
    print(f"Buckets dir : {buckets_dir}")
    print(f"Dry-run     : {args.dry_run}")
    print("=" * 70)

    dirs_to_scan = ["permanent", "dynamic", "feel"]
    if args.include_archive:
        dirs_to_scan.append("archive")

    total_scanned = 0
    total_upgraded = 0
    total_errors = 0
    examples = []

    for dname in dirs_to_scan:
        dpath = Path(buckets_dir) / dname
        if not dpath.exists():
            continue
        for root, _, files in os.walk(dpath):
            for fname in files:
                if not fname.lower().endswith(".md"):
                    continue
                fpath = Path(root) / fname
                total_scanned += 1
                changed, msg = migrate_file(fpath, args.dry_run)
                if changed:
                    total_upgraded += 1
                    if len(examples) < 5:
                        examples.append(f"  - {fpath.relative_to(buckets_dir)} : {msg}")
                if "ERROR" in msg:
                    total_errors += 1
                    print(f"[ERROR] {fpath}: {msg}")

    print("\n--- Summary ---")
    print(f"Scanned files     : {total_scanned}")
    print(f"Would upgrade     : {total_upgraded}" if args.dry_run else f"Upgraded files    : {total_upgraded}")
    print(f"Errors            : {total_errors}")

    if examples:
        print("\nExample changes:")
        print("\n".join(examples))

    if args.dry_run:
        print("\n[DRY-RUN] No files were modified. Re-run without --dry-run to apply.")

    print("\nMigration complete." + (" (dry-run)" if args.dry_run else ""))
    sys.exit(1 if total_errors > 0 else 0)


if __name__ == "__main__":
    main()
