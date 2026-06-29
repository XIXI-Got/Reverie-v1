#!/usr/bin/env python3
"""Regression script for layered surfacing policy."""
import sys

from card_surfacing import CardSurfacing
from utils import load_config

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

sf = CardSurfacing(load_config())
state = None
continuity = None

scenarios = [
    ("小猫咪", None),
    ("好可爱", None),
    ("毛茸茸的", None),
    ("今天天气不错", None),
    ("继续", {
        "chain_id": "abc123def456",
        "card_id": "card0001",
        "node_end": 12,
    }),
    ("我们之前聊过那个项目吗", None),
    ("还记得上次说的吗", None),
]

for i, (q, cont) in enumerate(scenarios):
    r = sf.surface_with_policy(
        q,
        message_count=i + 1,
        surface_state=state,
        continuity=continuity or cont,
    )
    if r.get("clear_state"):
        state = None
    elif r.get("new_state"):
        state = r["new_state"]
    if cont:
        continuity = cont
    hits = r.get("hits") or []
    h = hits[0] if hits else {}
    em = (h.get("emotion_line") or "")[:40]
    print(
        f"{i+1} {q!r} popup={r.get('show_popup')} "
        f"mode={h.get('surface_mode')} layer={h.get('layer')} "
        f"about={h.get('about')} em={em!r}"
    )
