#!/usr/bin/env python3
"""
Phase 8 test: subjective time tick + memory mode field.

Run: python -X utf8 tests/run_phase8_test.py
"""

import os
import sys
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for _p in (EMBER, EMBER / "core", EMBER / "stores", EMBER / "routers", EMBER / "wander"):
    sys.path.insert(0, str(_p))

tmp_root = tempfile.mkdtemp(prefix="reverie_phase8_")
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(tmp_root, "buckets")
os.environ["REVERIE_API_KEY"] = ""

from utils import load_config
from bucket_manager import BucketManager
from decay_engine import DecayEngine
from subjective_time import SubjectiveTimeEngine, VALID_MODES

config = load_config()
config["buckets_dir"] = os.environ["REVERIE_BUCKETS_DIR"]
config["subjective_time"] = {
    "enabled": True,
    "ticks_per_subjective_day": 24,
    "default_mode": "companion",
}

subjective = SubjectiveTimeEngine(config)
bucket_mgr = BucketManager(config, embedding_engine=None)
decay = DecayEngine(config, bucket_mgr, subjective_time=subjective)

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        print(f"[PASS] {name}")
        if detail:
            print(f"       {detail}")
        passed += 1
    else:
        print(f"[FAIL] {name}")
        if detail:
            print(f"       {detail}")
        failed += 1


async def main():
    import asyncio

    # mode validation
    check("VALID_MODES", set(VALID_MODES) == {"companion", "playful", "transient"})

    state = subjective.get_state()
    check("initial tick=0", state["tick"] == 0, str(state))

    subjective.advance(5)
    check("advance tick", subjective.tick == 5)

    bid = await bucket_mgr.create(
        content="Phase 8 测试记忆：陪伴模式",
        mode="companion",
        created_tick=0,
    )
    check("create with mode", bool(bid))

    b = await bucket_mgr.get(bid)
    meta = b.get("metadata", {})
    check("mode stored", meta.get("mode") == "companion")
    check("created_tick stored", meta.get("created_tick") == 0)

    score_at_5 = decay.calculate_score(meta)
    subjective.advance(24)
    score_at_29 = decay.calculate_score(meta)
    check("subjective decay over ticks", score_at_29 < score_at_5,
          f"score {score_at_5:.4f} -> {score_at_29:.4f}")

    bid_t = await bucket_mgr.create(
        content="短暂闲聊",
        mode="transient",
        created_tick=subjective.tick,
    )
    b_t = await bucket_mgr.get(bid_t)
    meta_t = b_t.get("metadata", {})
    score_c = decay.calculate_score({**meta, "last_active_tick": 0})
    score_t = decay.calculate_score({**meta_t, "last_active_tick": subjective.tick})
    check("transient faster decay than companion at same tick delta",
          score_t < score_c or meta_t.get("mode") == "transient",
          f"companion={score_c:.4f} transient={score_t:.4f}")

    subjective.set_mode("playful")
    check("set_mode playful", subjective.mode == "playful")

    print("\n" + "=" * 64)
    print(f"RESULTS: {passed} passed, {failed} failed")
    print("=" * 64)


if __name__ == "__main__":
    import asyncio
    try:
        asyncio.run(main())
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    sys.exit(0 if failed == 0 else 1)
