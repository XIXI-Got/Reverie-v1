#!/usr/bin/env python3
"""Decay curve hot-reload updates calculate_score without replacing the loop."""
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for p in (EMBER, EMBER / "core", EMBER / "stores"):
    sys.path.insert(0, str(p))

passed = failed = 0


def check(name, cond, details=""):
    global passed, failed
    if cond:
        print(f"[PASS] {name}")
        passed += 1
    else:
        print(f"[FAIL] {name}")
        if details:
            print(f"       {details}")
        failed += 1


def main():
    from decay_engine import DecayEngine
    from decay_manager import DecayManager
    from decay_reload import apply_decay_hot_reload, CHANGE_LOG_NAME

    old_ts = (datetime.now() - timedelta(days=20)).isoformat(timespec="seconds")
    meta = {
        "importance": 5,
        "activation_count": 1,
        "created": old_ts,
        "last_active": old_ts,
        "type": "event",
        "arousal": 0.3,
    }
    card = {
        "id": "card_d1",
        "category": "个人记忆",
        "importance": 0.8,
        "created": old_ts,
        "updated": old_ts,
    }

    cfg = {
        "decay": {
            "lambda": 0.05,
            "adaptive": {"enabled": False},
            "domain_mode": {"enabled": False},
            "personal": {"lambda": 0.05, "subjective_time": False},
            "check_interval_hours": 24,
        }
    }
    engine = DecayEngine(cfg, bucket_mgr=None)
    engine._running = True
    mgr = DecayManager(cfg, card_store=None)
    mgr._running = True
    loop_task_id = id(engine._task)

    score_bucket_before = engine.calculate_score(meta)
    score_card_before = mgr.calculate_score(card)
    check("baseline bucket score > 0", score_bucket_before > 0, str(score_bucket_before))
    check("baseline card score > 0", score_card_before > 0, str(score_card_before))

    tmp = tempfile.mkdtemp(prefix="ember_decay_")
    try:
        result = apply_decay_hot_reload(
            cfg,
            {"lambda": 0.9, "personal": {"lambda": 0.9}},
            decay_engine=engine,
            card_decay=mgr,
            buckets_dir=tmp,
        )
        check("hot reload reports decay", "decay" in result.get("updated", []), str(result))
        check("live engine lambda updated", abs(float(engine.decay_lambda) - 0.9) < 1e-9, str(engine.decay_lambda))
        check("card engine lambda updated", abs(float(mgr.personal_params["lambda"]) - 0.9) < 1e-9)
        check("archive loop flag untouched", engine._running is True)
        check("card loop flag untouched", mgr._running is True)
        check("engine instance not replaced", id(engine._task) == loop_task_id)

        score_bucket_after = engine.calculate_score(meta)
        score_card_after = mgr.calculate_score(card)
        check(
            "bucket score changed with lambda",
            score_bucket_after != score_bucket_before,
            f"{score_bucket_before} -> {score_bucket_after}",
        )
        check(
            "card score changed with lambda",
            score_card_after != score_card_before,
            f"{score_card_before} -> {score_card_after}",
        )
        log_path = os.path.join(tmp, "derived", CHANGE_LOG_NAME)
        check("change_log written", os.path.isfile(log_path))
        if os.path.isfile(log_path):
            body = Path(log_path).read_text(encoding="utf-8")
            check("change_log has decay_params", '"change": "decay_params"' in body or '"change":"decay_params"' in body, body[:200])
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print("=" * 64)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 64)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
