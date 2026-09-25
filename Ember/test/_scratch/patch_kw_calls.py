#!/usr/bin/env python3
"""批量更新 keywords_for_search / extract_keywords 调用点（传入 config）。"""
import io

edits = [
    ("core/chain_surfacing.py",
     "keywords_for_search(q_strip, mode)",
     "keywords_for_search(q_strip, mode, config=config)"),
    ("core/chain_surfacing.py",
     "keywords_for_search(query, mode), cfg",
     "keywords_for_search(query, mode, config=cfg), cfg"),
    ("core/chain_surfacing.py",
     "keywords_for_search(query, mode), config",
     "keywords_for_search(query, mode, config=config), config"),
    ("core/chain_surfacing.py",
     "keywords_for_search(query, mode), self.config",
     "keywords_for_search(query, mode, config=self.config), self.config"),
    ("core/chat_engine.py",
     'keywords_for_search(q, "fuzzy")',
     'keywords_for_search(q, "fuzzy", config=self.config)'),
    ("core/memory_query.py",
     "keywords_for_search(kw, mode), config",
     "keywords_for_search(kw, mode, config=config), config"),
    ("core/surface_state.py",
     'keywords_for_search(query, "fuzzy")',
     'keywords_for_search(query, "fuzzy", config=config)'),
    ("core/live_card_bridge.py",
     "extract_keywords(turn_text)",
     "extract_keywords(turn_text, config=self.config)"),
    ("core/live_card_bridge.py",
     "extract_keywords(user_text or turn_text)",
     "extract_keywords(user_text or turn_text, config=self.config)"),
]

for path, old, new in edits:
    src = io.open(path, encoding="utf-8").read()
    n = src.count(old)
    if n == 0:
        print(f"[skip] {path}: '{old[:40]}' not found", flush=True)
        continue
    src = src.replace(old, new)
    io.open(path, "w", encoding="utf-8").write(src)
    print(f"{path}: replaced {n}x", flush=True)
