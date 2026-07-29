#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Root compatibility shim for the Ember REST API.

Canonical implementation: Ember/api.py
Prefer:  cd Ember && python api.py
         (default port 1314; set API_PORT=8080 for legacy scripts)

Old flat-layout sources live under legacy/.
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

_EMBER = Path(__file__).resolve().parent / "Ember"
_API = _EMBER / "api.py"
if not _API.is_file():
    raise SystemExit(f"Ember API not found: {_API}")

for p in (_EMBER, _EMBER / "core", _EMBER / "stores", _EMBER / "wander", _EMBER / "routers"):
    s = str(p)
    if s not in sys.path:
        sys.path.insert(0, s)

if __name__ == "__main__":
    sys.argv[0] = str(_API)
    runpy.run_path(str(_API), run_name="__main__")
else:
    _ns = runpy.run_path(str(_API), run_name="api")
    for _k, _v in _ns.items():
        if _k == "__name__":
            continue
        globals()[_k] = _v