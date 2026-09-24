#!/usr/bin/env python3
"""微量验证（适配 Cursor 新版流水线）：
原始 → 我→用户名 替换 → 触发层 → jieba（保留单字）→ 2词顺切 → 屏蔽 → 最终 kws
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))

from utils import load_config  # noqa: E402
import memory_match as mm  # noqa: E402

cfg = load_config()
me = (cfg.get("memory_match", {}).get("profile_name") or "").strip() or "用户"
print(f"profile_name 配置 = {(cfg.get('memory_match', {}) or {}).get('profile_name')!r} → 我→'{me}'", flush=True)

for q in ["你还记得我叫什么名字吗？", "我住在哪里？", "我的运动习惯是什么？",
          "陈哲是做什么的？", "我10公里比赛成绩多少？"]:
    kws = mm.keywords_for_search(q, "fuzzy", config=cfg)
    print(f"\n{q}", flush=True)
    print(f"  最终 kws = {kws}", flush=True)
