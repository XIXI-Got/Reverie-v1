# -*- coding: utf-8 -*-
import json
import re
from pathlib import Path

root = Path(__file__).resolve().parent
d = json.loads((root / "M4_pilot.json").read_text(encoding="utf-8"))
u = json.loads((root / "M4_pilot_user.json").read_text(encoding="utf-8"))
a = json.loads((root / "M4_pilot_ai.json").read_text(encoding="utf-8"))
old = json.loads((root / "M4.json").read_text(encoding="utf-8"))
html = root / "M4_pilot.html"
marks = json.loads((root.parent / "marks" / "M4.json").read_text(encoding="utf-8"))

print("merged", len(d), "user", len(u), "ai", len(a))
turns = [x["turn"] for x in d]
print("turn range", min(turns), max(turns), "unique", len(set(turns)))
print("each turn 2", all(turns.count(t) == 2 for t in range(1, 127)))
print(
    "roles per turn",
    all({x["role"] for x in d if x["turn"] == t} == {"user", "ai"} for t in range(1, 127)),
)
print("old M4.json still", len(old), "first", old[0]["text"][:24])
banned = [
    "订婚",
    "重投",
    "确认邮件",
    "点开链接",
    "开源",
    "六月就这样",
    "六月了",
    "五月过了",
    "未婚夫",
    "领证",
    "八月",
    "面试",
]
blob = "".join(x["text"] for x in d)
print("banned hits", [b for b in banned if b in blob])
part = re.compile(r"[呀呢哦啦嘛]")
miss = [x["turn"] for x in u if not part.search(x["text"])]
print("user no particle", miss)
print("T1 start", u[0]["text"][:6])
print("html exists", html.exists(), html.stat().st_size if html.exists() else 0)
sleeps = [
    x["turn"]
    for x in u
    if "困了" in x["text"] and ("明早再聊" in x["text"] or "明早再和你聊" in x["text"])
]
morns = [x["turn"] for x in u if x["text"].startswith("早")]
walks = [x["turn"] for x in u if "回头再聊" in x["text"] or x["text"].startswith("我先去遛狗")]
backs = [x["turn"] for x in u if x["text"].startswith("遛完了")]
print("sleep n=", len(sleeps), sleeps)
print("morning n=", len(morns), morns)
print("walk", walks)
print("back", backs)
print(
    "ai 回聊",
    sum(1 for x in a if x["text"] == "回聊。"),
    "晚安",
    sum(1 for x in a if x["text"] == "困了就睡吧，晚安。"),
)
print("marks note", marks.get("note"))
for f in marks["facts"]:
    print(f["id"], f["turns"], (f.get("note") or "")[:48])
