#!/usr/bin/env python3
"""Smoke test: topic_mode + live_chain + card policy."""
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from card_surfacing import CardSurfacing
from live_chain import LiveChainStore
from topic_mode import resolve_topic_mode
from utils import load_config

cfg = load_config()
conv = {"id": "testconv001", "messages": [], "fresh_page_state": None}

turns = [
    "你好呀",
    "你还记得摩尔斯码吗",
    "另起一页吧~我现在想聊点别的",
    "我想跟你谈论一下生命的延续~",
]

lc = LiveChainStore(cfg)
lc.ensure_chain(conv["id"])

for i, q in enumerate(turns):
    mode = resolve_topic_mode(q, conv, i + 1, cfg)
    sf = CardSurfacing(cfg)
    cfg_run = dict(cfg)
    cfg_run["surfacing_session"] = {"topic_mode": mode, "message_count": i + 1}
    sf.config = cfg_run
    policy = sf.surface_with_policy(q, message_count=i + 1)
    live = lc.pack_tail_hit(conv["id"])
    print(f"{i+1} {q!r}")
    print(f"   mode={mode} cards={len(policy.get('hits') or [])} live={bool(live)}")
    if mode == "fresh_page" and q.startswith("另起"):
        from topic_mode import build_fresh_page_state
        conv["fresh_page_state"] = build_fresh_page_state(i + 2)
    lc.append_turn(conv["id"], q, f"[模拟回复{i+1}]")
