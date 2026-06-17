#!/usr/bin/env python3
"""
run_compare.py — Sequential multi-profile comparison driver.

Runs test_loop.py against several config profiles, each with its own API
port + bucket dir, then generates a comparison CSV.

Profiles:
  fuzzy_0.3     fuzzy-only, threshold=0.3  (baseline, copy existing run_001)
  fuzzy_0.6     fuzzy-only, threshold=0.6  (tighter hallucination check)
  ollama_fuzzy  ollama bge-large-zh-v1.5 + fuzzy hybrid, threshold=0.3
  gemini_fuzzy  gemini-embedding-001 + fuzzy hybrid, threshold=0.3  (needs key)

Usage:
  python run_compare.py --all
  python run_compare.py --profiles fuzzy_high ollama_fuzzy
  python run_compare.py --all --skip-existing   # skip profiles with results
"""

import json
import os
import subprocess
import sys
import time
import argparse
import csv
import shutil
import stat
from pathlib import Path
from collections import defaultdict

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # Reverie-v1 root
DATA_FILE = HERE / "test_data.json"
RESULTS_DIR = HERE / "results"

PROFILES = {
    "fuzzy_0.3": {
        "name": "Fuzzy only (min_score=0.15)",
        "config": {
            "embedding": {"enabled": False},
            "chains": {"enabled": True},
            "memory_match": {"min_score": 0.15},
            "surfacing": {"fuzzy_threshold": 0.3},
        },
        "port": 8081,
        "env": {},
        "skip_if": "run_fuzzy_0.3.json",
    },
    "fuzzy_0.25": {
        "name": "Fuzzy only (min_score=0.25)",
        "config": {
            "embedding": {"enabled": False},
            "chains": {"enabled": True},
            "memory_match": {"min_score": 0.25},
            "surfacing": {"fuzzy_threshold": 0.3},
        },
        "port": 8082,
        "env": {},
        "skip_if": "run_fuzzy_0.25.json",
    },
    "ollama_fuzzy": {
        "name": "Ollama bge-large-zh-v1.5 + vectors",
        "config": {
            "embedding": {
                "enabled": True,
                "model": "quentinz/bge-large-zh-v1.5",
                "base_url": "http://localhost:11434/v1",
                "api_key": "ollama",
                "auto_start_ollama": False,
                "pull_on_startup": False,
                "warmup_on_startup": True,
                "startup_wait_seconds": 30,
            },
            "chains": {"enabled": True},
            "memory_match": {"min_score": 0.15},
        },
        "port": 8083,
        "env": {},
        "skip_if": "run_ollama_fuzzy.json",
    },
    "gemini_fuzzy": {
        "name": "Gemini embedding-001 + vectors",
        "config": {
            "embedding": {
                "enabled": True,
                "model": "gemini-embedding-001",
                "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                "auto_start_ollama": False,
            },
            "chains": {"enabled": True},
            "memory_match": {"min_score": 0.15},
        },
        "port": 8084,
        "env_key": "REVERIE_API_KEY",
        "env_key_prompt": "Gemini API key",
        "skip_if": "run_gemini_fuzzy.json",
    },
}


def _write_yaml(path: Path, data: dict) -> None:
    """Minimal YAML writer for our flat config sections."""
    lines = []
    for section, values in data.items():
        if not values:
            continue
        if isinstance(values, dict):
            lines.append(f"{section}:")
            for k, v in values.items():
                if isinstance(v, bool):
                    lines.append(f"  {k}: {str(v).lower()}")
                elif isinstance(v, str):
                    lines.append(f'  {k}: "{v}"')
                else:
                    lines.append(f"  {k}: {v}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _env_str(env: dict, extra: dict | None = None) -> dict[str, str]:
    """Build safe env dict for subprocess."""
    base = os.environ.copy()
    base.update({k: str(v) for k, v in env.items()})
    if extra:
        base.update({k: str(v) for k, v in extra.items()})
    return base


def wait_api_ready(port: int, timeout: int = 120) -> bool:
    """Poll /api/health until 200 or timeout."""
    import urllib.request
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            resp = urllib.request.urlopen(f"http://localhost:{port}/api/health", timeout=3)
            if resp.status == 200:
                return True
        except Exception:
            pass
        time.sleep(1.5)
    return False


def _on_rm_error(func, path, exc_info):
    """Handle readonly files on Windows during rmtree."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def run_profile(profile_id: str, profile: dict, skip_existing: bool = False,
                extra_env: dict | None = None) -> bool:
    """Start API, run test_loop, kill API. Return True on success."""
    port = profile["port"]
    bucket_dir = ROOT / f"buckets_{profile_id}"
    output_file = RESULTS_DIR / profile.get("skip_if", f"run_{profile_id}.json")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    if skip_existing and output_file.exists():
        print(f"  [skip] {output_file.name} already exists")
        return False

    print(f"\n{'='*60}")
    print(f"  Profile: {profile_id} — {profile['name']}")
    print(f"  Port: {port}  |  Buckets: {bucket_dir.name}")
    print(f"{'='*60}")

    # Prepare buckets
    shutil.rmtree(str(bucket_dir), ignore_errors=True, onerror=_on_rm_error)
    bucket_dir.mkdir(exist_ok=True)

    # Write config
    cfg_path = ROOT / f"config_{profile_id}.yaml"
    _write_yaml(cfg_path, profile["config"])
    print(f"  Config: {cfg_path.name}")

    # Start API
    env = _env_str(profile.get("env", {}), extra_env)
    env["REVERIE_CONFIG"] = str(cfg_path)
    env["REVERIE_BUCKETS_DIR"] = str(bucket_dir)
    env["API_PORT"] = str(port)

    api_log = ROOT / f"api_{profile_id}.log"
    api_proc = subprocess.Popen(
        [sys.executable, "api.py"],
        cwd=str(ROOT),
        env=env,
        stdout=open(api_log, "w", encoding="utf-8"),
        stderr=subprocess.STDOUT,
    )
    print(f"  API logs → {api_log.name}")
    print(f"  API PID: {api_proc.pid}")

    try:
        print(f"  Waiting for API on :{port} ...")
        if not wait_api_ready(port, timeout=120):
            print(f"  [FAIL] API did not become ready within 120s")
            return False
        print(f"  API ready")

        # Reset + auth is automatic in test_loop

        # Run test_loop
        cmd = [
            sys.executable, str(HERE / "test_loop.py"),
            "--data", str(DATA_FILE),
            "--output", str(output_file),
            "--api-base", f"http://localhost:{port}",
            "--reset",
        ]
        print(f"  Running test_loop ...")
        result = subprocess.run(cmd, cwd=str(HERE), capture_output=False)
        if result.returncode != 0:
            print(f"  [FAIL] test_loop exited with code {result.returncode}")
            return False

        print(f"  [OK] → {output_file.name}")
        return True

    finally:
        print(f"  Shutting down API ...")
        api_proc.terminate()
        try:
            api_proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            api_proc.kill()
        # Cleanup temp config
        cfg_path.unlink(missing_ok=True)


def generate_csv(profile_ids: list[str]) -> None:
    """Read all result JSONs and produce a comparison CSV + print table."""
    rows = []
    for pid in profile_ids:
        path = RESULTS_DIR / f"run_{pid}.json"
        if not path.exists():
            print(f"  [warn] {path.name} not found, skipping")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        rec = data["recall_records"]
        ctl = data["control_records"]
        trp = data["trap_records"]
        name = PROFILES.get(pid, {}).get("name", pid)

        # TEST per checkpoint
        by_cp = defaultdict(list)
        for r in rec:
            by_cp[r["tested_at_turn"]].append(r["passed"])
        test_cp = {cp: f"{sum(v)/len(v):.0%}" if v else "-"
                   for cp, v in sorted(by_cp.items())}

        # CONTROL per offset
        by_off = defaultdict(list)
        for r in ctl:
            by_off[r.get("offset", "?")].append(r["passed"])
        ctl_off = {off: f"{sum(v)/len(v):.0%}" if v else "-"
                   for off, v in sorted(by_off.items(), key=lambda x: x[0] if isinstance(x[0], int) else 0)}

        # Overall
        test_ok = sum(1 for r in rec if r["passed"])
        ctl_ok = sum(1 for r in ctl if r["passed"])
        hall = sum(1 for r in trp if r["hallucinated"])

        row = {
            "profile": pid,
            "name": name,
            "test_overall": f"{test_ok}/{len(rec)} ({test_ok/len(rec):.0%})" if rec else "-",
            "control_overall": f"{ctl_ok}/{len(ctl)} ({ctl_ok/len(ctl):.0%})" if ctl else "-",
            "hallucination": f"{hall}/{len(trp)}",
            **{f"test_cp{cp}": v for cp, v in test_cp.items()},
            **{f"ctl_off{o}": v for o, v in ctl_off.items()},
        }
        rows.append(row)

    if not rows:
        print("\nNo results to compare.")
        return

    # CSV
    csv_path = RESULTS_DIR / "comparison.csv"
    all_keys = sorted(set().union(*(r.keys() for r in rows)),
                      key=lambda k: ("test_cp" in k, k))
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=all_keys)
        writer.writeheader()
        writer.writerows(rows)

    # Table
    print(f"\n{'='*80}")
    print("  COMPARISON TABLE")
    print(f"{'='*80}")
    for r in rows:
        print(f"\n  {r['profile']} — {r['name']}")
        print(f"    TEST overall:  {r['test_overall']}")
        print(f"    TEST checkpoints: ", end="")
        cps = [f"@{k.removeprefix('test_cp')}→{r[k]}" for k in sorted(r) if k.startswith("test_cp")]
        print("  ".join(cps))
        print(f"    CONTROL overall: {r['control_overall']}")
        print(f"    CONTROL offsets: ", end="")
        cos = [f"+{k.removeprefix('ctl_off')}→{r[k]}" for k in sorted(r) if k.startswith("ctl_off")]
        print("  ".join(cos))
        print(f"    Hallucination:  {r['hallucination']}")

    print(f"\n  CSV saved to {csv_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Multi-profile comparison runner")
    parser.add_argument("--profiles", nargs="+", choices=list(PROFILES),
                        help="Profiles to run (default: all except gemini)")
    parser.add_argument("--all", action="store_true", help="Run all profiles")
    parser.add_argument("--skip-existing", action="store_true",
                        help="Skip profiles whose results file exists")
    parser.add_argument("--compare-only", action="store_true",
                        help="Only generate CSV from existing results")
    parser.add_argument("--gemini-key", default=None, help="Gemini API key for gemini_fuzzy profile")
    args = parser.parse_args()

    if args.compare_only:
        generate_csv(list(PROFILES))
        sys.exit(0)

    if args.all:
        profile_ids = list(PROFILES)
    elif args.profiles:
        profile_ids = args.profiles
    else:
        # Default: skip gemini unless key provided
        profile_ids = [k for k in PROFILES if k != "gemini_fuzzy"]

    # Check gemini key
    if "gemini_fuzzy" in profile_ids and not args.gemini_key:
        gemini_key = os.environ.get("REVERIE_API_KEY") or os.environ.get("GEMINI_API_KEY") or ""
        if not gemini_key:
            print("  [skip] gemini_fuzzy: no API key (use --gemini-key or set REVERIE_API_KEY)")
            profile_ids.remove("gemini_fuzzy")

    ok = []
    for pid in profile_ids:
        extra = {}
        if pid == "gemini_fuzzy":
            extra = {"REVERIE_API_KEY": args.gemini_key or os.environ.get("REVERIE_API_KEY", "")}
        success = run_profile(pid, PROFILES[pid], skip_existing=args.skip_existing, extra_env=extra)
        if success:
            ok.append(pid)

    print(f"\n{'='*60}")
    print(f"  Completed: {len(ok)}/{len(profile_ids)} profiles")
    print(f"  OK: {ok}")
    print(f"{'='*60}")

    generate_csv(ok)
