#!/usr/bin/env python3
"""Pre-commit: staged text sources must be valid UTF-8."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TEXT_EXTS = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".json", ".md", ".yaml", ".yml", ".css", ".html",
    ".bat", ".ps1", ".sh", ".toml", ".txt",
}


def staged_paths() -> list[str]:
    out = subprocess.check_output(
        ["git", "diff", "--cached", "--name-only", "-z"],
        stderr=subprocess.DEVNULL,
    )
    return [p for p in out.decode("utf-8", errors="replace").split("\0") if p]


def main() -> int:
    bad: list[str] = []
    for rel in staged_paths():
        path = Path(rel)
        if path.suffix.lower() not in TEXT_EXTS:
            continue
        if not path.is_file():
            continue
        raw = path.read_bytes()
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            bad.append(rel)
    if bad:
        print("check_source_encoding: not valid UTF-8:")
        for item in bad:
            print(f"  {item}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
