#!/usr/bin/env python3
# CLI wrapper for demo_seed.seed_demo — see demo_seed.py for data definitions.

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from demo_seed import seed_demo


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Reverie demo memories")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-run even if marker exists (clears existing demo first)",
    )
    args = parser.parse_args()
    result = asyncio.run(seed_demo(force=args.force))
    print(result)


if __name__ == "__main__":
    main()
