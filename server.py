#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Root compatibility shim for the Ember MCP server.

Canonical implementation: Ember/server.py
Prefer:  cd Ember && python server.py

Old flat-layout sources live under legacy/.
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

_EMBER = Path(__file__).resolve().parent / "Ember"
_SERVER = _EMBER / "server.py"
if not _SERVER.is_file():
    raise SystemExit(f"Ember MCP server not found: {_SERVER}")

for p in (_EMBER, _EMBER / "core", _EMBER / "stores", _EMBER / "wander", _EMBER / "routers"):
    s = str(p)
    if s not in sys.path:
        sys.path.insert(0, s)

if __name__ == "__main__":
    sys.argv[0] = str(_SERVER)
    runpy.run_path(str(_SERVER), run_name="__main__")
else:
    _ns = runpy.run_path(str(_SERVER), run_name="server")
    for _k, _v in _ns.items():
        if _k == "__name__":
            continue
        globals()[_k] = _v