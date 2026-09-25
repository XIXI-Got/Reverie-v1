#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Isolated Ember memory lab.

Live memories stay in core/buckets. This lab is test/data-memory-lab and is
safe to wipe.

Usage:
  python test/eval/memory_lab.py status
  python test/eval/memory_lab.py wipe
  python test/eval/memory_lab.py inject [--force]
  python test/eval/memory_lab.py serve [--port 1320]
  python test/eval/memory_lab.py eval [--force] [--embed] [--store PATH] [--inject-json PATH]
  python test/eval/memory_lab.py topic-import [--force] [--resume] [--variant v1|v2]
  python test/eval/memory_lab.py clean-live
"""
from __future__ import annotations

import argparse
import io
import os
import subprocess
import sys

EVAL_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.dirname(EVAL_DIR)
ROOT = os.path.dirname(TEST_DIR)
sys.path.insert(0, TEST_DIR)
from _paths import TOOLS_DIR  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, ROOT)

from lab_store import (  # noqa: E402
    clean_test_loop_residue,
    default_lab_dir,
    ensure_lab_dir,
    lab_status,
    topic_lab_dir,
    wipe_lab_store,
)

LAB = default_lab_dir()
DEFAULT_PORT = "1320"


def _setup_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
            return
        except Exception:
            pass
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


def _print_status(payload: dict) -> None:
    for k, v in payload.items():
        print(f"{k}: {v}")


def cmd_status(_: argparse.Namespace) -> int:
    ensure_lab_dir(LAB)
    _print_status(lab_status(LAB))
    return 0


def cmd_wipe(_: argparse.Namespace) -> int:
    ensure_lab_dir(LAB)
    out = wipe_lab_store(LAB)
    _print_status(out)
    legacy = os.path.join(TEST_DIR, "data-corpus-qa-buckets")
    if os.path.isdir(legacy) and os.path.abspath(legacy) != os.path.abspath(LAB):
        print("[memory-lab] also wiping leftover data-corpus-qa-buckets", flush=True)
        _print_status(wipe_lab_store(legacy))
    return 0


def cmd_inject(args: argparse.Namespace) -> int:
    ensure_lab_dir(LAB)
    cmd = [sys.executable, os.path.join(TOOLS_DIR, "inject_corpus.py")]
    if args.force:
        cmd.append("--force")
    return subprocess.call(cmd, cwd=ROOT)


def cmd_serve(args: argparse.Namespace) -> int:
    ensure_lab_dir(LAB)
    env = os.environ.copy()
    env["REVERIE_BUCKETS_DIR"] = LAB
    env["EMBER_LAB_STORE"] = "1"
    env["API_PORT"] = str(args.port)
    print(f"[memory-lab] buckets={LAB}", flush=True)
    print(f"[memory-lab] api=http://127.0.0.1:{args.port}", flush=True)
    print(
        f"[memory-lab] Vite: set EMBER_API_PROXY=http://127.0.0.1:{args.port} then npm run dev",
        flush=True,
    )
    return subprocess.call(
        [sys.executable, os.path.join(ROOT, "api.py"), "--port", str(args.port)],
        cwd=ROOT,
        env=env,
    )


def cmd_eval(args: argparse.Namespace) -> int:
    cmd = [sys.executable, os.path.join(EVAL_DIR, "run_ember_recall_eval.py")]
    if args.force:
        cmd.append("--force")
    elif args.inject:
        cmd.append("--inject")
    if args.embed:
        cmd.append("--embed")
    if args.k:
        cmd.extend(["--k", args.k])
    if args.store:
        cmd.extend(["--store", args.store])
    if args.inject_json:
        cmd.extend(["--inject-json", args.inject_json])
    if args.out_name:
        cmd.extend(["--out-name", args.out_name])
    return subprocess.call(cmd, cwd=ROOT)


def cmd_topic_import(args: argparse.Namespace) -> int:
    cmd = [sys.executable, os.path.join(TOOLS_DIR, "import_topic_corpus.py")]
    if args.force:
        cmd.append("--force")
    if args.resume:
        cmd.append("--resume")
    if args.variant:
        cmd.extend(["--variant", args.variant])
    return subprocess.call(cmd, cwd=ROOT)


def cmd_clean_live(_: argparse.Namespace) -> int:
    live = os.path.join(ROOT, "core", "buckets")
    out = clean_test_loop_residue(live)
    _print_status(out)
    return 0


def main() -> int:
    _setup_stdio()
    ap = argparse.ArgumentParser(description="Ember isolated memory lab")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="show lab store counts")
    sub.add_parser("wipe", help="complete wipe of the lab store")
    p_inj = sub.add_parser("inject", help="inject Shenyan corpus into the lab")
    p_inj.add_argument("--force", action="store_true")
    p_srv = sub.add_parser("serve", help="run API against the lab store")
    p_srv.add_argument("--port", default=DEFAULT_PORT)
    p_ev = sub.add_parser("eval", help="run Ember retrieval eval on qa.json")
    p_ev.add_argument("--inject", action="store_true")
    p_ev.add_argument("--force", action="store_true")
    p_ev.add_argument("--embed", action="store_true")
    p_ev.add_argument("--k", default="1,3,5,10,20")
    p_ev.add_argument("--store", default="")
    p_ev.add_argument("--inject-json", default="")
    p_ev.add_argument("--out-name", default="ember_recall")
    p_tp = sub.add_parser("topic-import", help="import corpus into a new topic-slice memory group")
    p_tp.add_argument("--force", action="store_true")
    p_tp.add_argument("--resume", action="store_true")
    p_tp.add_argument("--variant", choices=("v1", "v2"), default="v1")
    sub.add_parser("clean-live", help="remove test_loop leftovers from the live store")

    args = ap.parse_args()
    fn = {
        "status": cmd_status,
        "wipe": cmd_wipe,
        "inject": cmd_inject,
        "serve": cmd_serve,
        "eval": cmd_eval,
        "topic-import": cmd_topic_import,
        "clean-live": cmd_clean_live,
    }[args.cmd]
    return fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
