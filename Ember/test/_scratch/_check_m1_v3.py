# -*- coding: utf-8 -*-
import json, io, sys, os, collections
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
d = json.load(open(r"F:\AI_Sandbox\Reverie-v1\Ember\test\corpus\M1.json", encoding="utf-8"))

print("总条数:", len(d))
roles = collections.Counter(x.get("role") for x in d)
print("role:", dict(roles))
turns = [x["turn"] for x in d]
t_set = sorted(set(turns))
print("turn: %d..%d, 连续:%s" % (min(t_set), max(t_set), all(turns.count(t)==2 for t in t_set)))

user_lens = [len(x["text"]) for x in d if x["role"]=="user"]
ai_lens = [len(x["text"]) for x in d if x["role"]=="ai"]
def bucket(lens):
    c = collections.Counter()
    for l in lens:
        if l < 10: c["<10碎片"] += 1
        elif l <= 20: c["10-20短句"] += 1
        elif l <= 40: c["21-40"] += 1
        elif l <= 80: c["41-80中句"] += 1
        elif l <= 200: c["81-200长"] += 1
        else: c[">200讨论"] += 1
    return c
print("\nuser 长度分布:", dict(bucket(user_lens)))
print("ai 长度分布:", dict(bucket(ai_lens)))
print("user 平均: %.0f 字, ai 平均: %.0f 字" % (sum(user_lens)/len(user_lens), sum(ai_lens)/len(ai_lens)))

# 碎片检查：<10字的 user 文本内容
frag = [(x["turn"], x["text"]) for x in d if x["role"]=="user" and len(x["text"])<10]
print("\n=== user <10字碎片（共 %d 条）===" % len(frag))
for t, txt in frag[:15]:
    print("  turn%d: %s" % (t, txt))

# 事实点覆盖
all_text = " ".join(x["text"] for x in d)
facts = {
    "F_M1_01 陆衍": ["陆衍", "建筑"],
    "F_M1_02 年糕": ["年糕", "柯基"],
    "F_M1_03 顾明澜/林知夏": ["顾明澜", "林知夏"],
    "F_M1_04 王教授/单细胞": ["王教授", "单细胞"],
    "F_M1_05 学术/工业界": ["学术", "工业界"],
}
print("\n=== 事实点覆盖 ===")
for n, kws in facts.items():
    print("  %-20s %s" % (n, "OK" if all(k in all_text for k in kws) else "MISSING"))
bad = [m for m in ["我来记录","记录一下","让我记","总结一下","作为AI","作为助手"] if m in all_text]
print("\n刻意味:", bad if bad else "无")