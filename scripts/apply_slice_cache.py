#!/usr/bin/env python3
"""Apply cached topic-slice result to a chain (no LLM call)."""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from import_conversation import ImportConversationPipeline
from utils import load_config


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("chain_id")
    parser.add_argument("--no-cache", action="store_true", help="call LLM instead of cache")
    args = parser.parse_args()
    pipeline = ImportConversationPipeline(load_config())
    result = await pipeline.run_slice_now(
        args.chain_id,
        use_slice_cache=not args.no_cache,
    )
    print(result)
    return 0 if result.get("slice_status") == "done" else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
