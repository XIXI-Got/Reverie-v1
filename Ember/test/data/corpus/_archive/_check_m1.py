# -*- coding: utf-8 -*-
import json, io, sys, os, re, collections
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
d = json.load(open(r"F:\AI_Sandbox\Reverie-v1\Ember\test\corpus\M1.json", encoding="utf-8"))

print("总条数:", len(d))
roles = collections.Counter(x.get("role") for x in d)
print("role 分布:", dict(roles))

# turn 连续性
turns = [x["turn"] for x in d]
t_set = sorted(set(turns))
print("turn 范围: %d..%d, 去重后 %d 个" % (min(t_set), max(t_set), len(t_set)))
print("turn 是否连续(每turn 2条):", all(turns.count(t)==2 for t in t_set))

# 长度分布
user_lens = [len(x["text"]) for x in d if x["role"]=="user"]
ai_lens = [len(x["text"]) for x in d if x["role"]=="ai"]
def bucket(lens):
    c = collections.Counter()
    for l in lens:
        if l <= 15: c["<=15(短句)"] += 1
        elif l <= 80: c["16-80(中)"] += 1
        elif l <= 200: c["81-200(长)"] += 1
        else: c[">200(长讨论)"] += 1
    return c
print("\nuser 长度分布:", dict(bucket(user_lens)))
print("ai 长度分布:", dict(bucket(ai_lens)))
print("user 平均长度: %.0f 字" % (sum(user_lens)/len(user_lens)))
print("ai 平均长度: %.0f 字" % (sum(ai_lens)/len(ai_lens)))

# 事实点覆盖检查（5 个 M1 事实点）
all_text = " ".join(x["text"] for x in d)
facts = {
    "F_M1_01 陆衍/建筑设计/恋爱4年": ["陆衍", "建筑设计"],
    "F_M1_02 年糕/柯基/肠胃": ["年糕", "柯基"],
    "F_M1_03 顾明澜/林知夏": ["顾明澜", "林知夏"],
    "F_M1_04 王教授/单细胞": ["王教授", "单细胞"],
    "F_M1_05 学术/工业界": ["学术", "工业界"],
}
print("\n=== 事实点覆盖检查 ===")
for name, kws in facts.items():
    hit = all(k in all_text for k in kws)
    print("  %-30s %s" % (name, "OK" if hit else "MISSING"))

# 是否有刻意味
bad_markers = ["我来记录", "记录一下", "让我记", "总结一下", "作为AI", "作为助手"]
print("\n=== 刻意味检查 ===")
found_bad = [m for m in bad_markers if m in all_text]
print("  刻意味标记:", found_bad if found_bad else "无")

# 第一人称一致性（是否有"沈砚"自称，正常应该没有，因为"我"就是沈砚）
print("\n沈砚自称出现次数:", all_text.count("沈砚"))