"""Shared paths for test/eval, test/tools (E1 layout)."""
from __future__ import annotations

import os

TEST_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TEST_DIR)
DATA_DIR = os.path.join(TEST_DIR, "data")
OUTPUT_DIR = os.path.join(TEST_DIR, "output")
EVAL_DIR = os.path.join(TEST_DIR, "eval")
TOOLS_DIR = os.path.join(TEST_DIR, "tools")
