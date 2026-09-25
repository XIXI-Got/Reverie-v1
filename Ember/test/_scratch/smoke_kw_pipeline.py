#!/usr/bin/env python3
"""新检索词流水线冒烟：打印各查询的 kws + 触发层结果（只读，不写数据）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))

from utils import load_config  # noqa: E402
from memory_match import keywords_for_search, query_format_scan  # noqa: E402

cfg = load_config()
queries = [
    "你还记得我叫什么名字吗？",
    "我是做什么工作的？",
    "我住在哪里？",
    "我的运动习惯是什么？",
    "我什么时候做过手术？",
    "我10公里比赛成绩多少？",
    "我们现在带多少人？",
    "你和周言什么时候在一起的？",
    "圣诞去哪里玩了？",
    "十月份去马尔代夫得寄养更久，得提前跟店里说。",
    "电影《明天》讲了什么？",
    "之前聊过的服务器配置",
    "周末上午一般喜欢干什么",
    "跑步停了一周，今天才恢复五公里",
]
for q in queries:
    kws = keywords_for_search(q, "fuzzy", config=cfg)
    scan = query_format_scan(q, cfg)
    flags = [k for k in ("date", "time", "number", "location", "retro") if scan[k]]
    print(f"\n{q}")
    print(f"  kws = {kws}")
    print(f"  scan = flags:{flags} lits: d={scan['date_lits']} t={scan['time_lits']} n={scan['number_lits']} "
          f"book={scan['book_tokens']} today={scan['today_tok']} yest={scan['yesterday_tok']}")
