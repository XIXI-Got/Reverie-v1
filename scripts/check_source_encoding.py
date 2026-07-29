#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reject source files that contain NUL bytes (UTF-16 etc.).

Usage:
  python scripts/check_source_encoding.py              # scan staged files
  python scripts/check_source_encoding.py --all        # scan all tracked sources
  python scripts/check_source_encoding.py path1 path2  # scan given paths
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXT_SUFFIXES = {".py", ".md", ".json", ".yaml", ".yml", ".toml", ".txt", ".css", ".html", ".js", ".ts", ".tsx"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".ttf", ".otf", ".woff", ".woff2", ".jar", ".zip", ".gz", ".7z", ".exe", ".dll", ".so", ".dylib", ".bin", ".db", ".sqlite"}
HEAD_BYTES = 4096


def _is_candidate(path: Path) -> bool:
    suffix = path.suffix.lower()
    if suffix in BINARY_SUFFIXES:
        return False
    if suffix in TEXT_SUFFIXES:
        return True
    if suffix:
        return False
    try:
        rel = path.relative_to(ROOT)
    except ValueError:
        return False
    return bool(rel.parts) and rel.parts[0] in {"Ember", "scripts", "tests", "frontend"}


def _has_nul(path: Path) -> bool:
    try:
        data = path.read_bytes()[:HEAD_BYTES]
    except OSError as e:
        print(f"ERROR: cannot read {path}: {e}", file=sys.stderr)
        return True
    return b"\x00" in data


def _staged_files() -> list[Path]:
    try:
        out = subprocess.check_output(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
            cwd=ROOT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        print(f"ERROR: git staged list failed: {e}", file=sys.stderr)
        sys.exit(2)
    paths: list[Path] = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        p = ROOT / line
        if p.is_file() and _is_candidate(p):
            paths.append(p)
    return paths


def _tracked_files() -> list[Path]:
    try:
        out = subprocess.check_output(
            ["git", "ls-files"],
            cwd=ROOT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        print(f"ERROR: git ls-files failed: {e}", file=sys.stderr)
        sys.exit(2)
    paths: list[Path] = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        p = ROOT / line
        if p.is_file() and _is_candidate(p):
            paths.append(p)
    return paths


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="Scan all tracked source files")
    parser.add_argument("paths", nargs="*", help="Explicit paths to scan")
    args = parser.parse_args()

    if args.paths:
        files = [Path(p).resolve() for p in args.paths if Path(p).is_file()]
    elif args.all:
        files = _tracked_files()
    else:
        files = _staged_files()

    bad: list[Path] = []
    for path in files:
        if _has_nul(path):
            bad.append(path)

    if bad:
        print("Source encoding check FAILED - NUL bytes in first 4KB (likely UTF-16):", file=sys.stderr)
        for path in bad:
            try:
                rel = path.relative_to(ROOT)
            except ValueError:
                rel = path
            print(f"  {rel}", file=sys.stderr)
        print("Re-save as UTF-8 without BOM, then re-stage.", file=sys.stderr)
        return 1

    print(f"Source encoding check OK ({len(files)} file(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
