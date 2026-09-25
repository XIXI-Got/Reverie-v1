# -*- coding: utf-8 -*-
"""Scan M1–M5 corpus for deep-chat coverage and cross-month continuity."""
import json
import os
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
DEEP = 180
SEMI = 120


def load(name):
    with open(os.path.join(HERE, name + ".json"), encoding="utf-8") as f:
        rows = json.load(f)
    turns = OrderedDict()
    for r in rows:
        turns.setdefault(r["turn"], {})[r["role"]] = r["text"]
    return turns


def runs(turns, lo):
    out, cur = [], []
    for t, pair in turns.items():
        u, a = pair.get("user", ""), pair.get("ai", "")
        if len(u) >= lo and len(a) >= lo:
            cur.append(t)
        else:
            if cur:
                out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def snip(text, n=36):
    text = text.replace("\n", "")
    return text[:n] + ("…" if len(text) > n else "")


def has(turns, *kws):
    blob = " ".join(p.get("user", "") + p.get("ai", "") for p in turns.values())
    return all(k in blob for k in kws)


def first_turn(turns, kw):
    for t, p in turns.items():
        if kw in p.get("user", "") or kw in p.get("ai", ""):
            return t
    return None


def main():
    months = [("M1", 126), ("M2", 126), ("M3", 42), ("M4", 42), ("M5", 42)]
    data = {}
    print("=== turns ===")
    for name, expect in months:
        turns = load(name)
        n = len(turns)
        ok = n == expect or (name in ("M3", "M4", "M5") and n == 42)
        print(" %s %d turns (expect ~%d) %s" % (name, n, expect, "ok" if n >= min(expect, 42) else "SHORT"))
        data[name] = turns

    print("\n=== deep runs (both sides >= %d, consecutive) ===" % DEEP)
    deep_map = {}
    for name, turns in data.items():
        r = [x for x in runs(turns, DEEP) if len(x) >= 3]
        deep_map[name] = r
        if not r:
            print(" %s: NONE" % name)
            continue
        print(" %s:" % name)
        for block in r:
            lens = [(t, len(turns[t]["user"]), len(turns[t]["ai"])) for t in block]
            print("  T%s-%s (%d turns)  %s" % (
                block[0], block[-1], len(block),
                " ".join("T%d %d/%d" % x for x in lens)))
            print("   user: " + snip(turns[block[0]]["user"], 42))

    print("\n=== semi-long isolated (both >= %d, not in a 3-run) ===" % SEMI)
    for name, turns in data.items():
        covered = set()
        for b in deep_map[name]:
            covered.update(b)
        hits = []
        for t, p in turns.items():
            if t in covered:
                continue
            if len(p.get("user", "")) >= SEMI and len(p.get("ai", "")) >= SEMI:
                hits.append(t)
        print(" %s: %s" % (name, hits[:12] if hits else "—"))

    print("\n=== continuity ===")
    m1, m2, m3, m4, m5 = data["M1"], data["M2"], data["M3"], data["M4"], data["M5"]
    checks = [
        ("紧的聚类图从 M1 跟到 M3", has(m1, "紧") and has(m2, "紧的图") and has(m3, "紧的那版")),
        ("工业界三月搁着，四月被掀仍搁着，五月划招聘", has(m1, "搁着") and has(m2, "陈嘉树") and has(m2, "搁着") and has(m3, "招聘")),
        ("陆衍建筑设计加班 → 节点过了一截", has(m1, "建筑设计") and has(m2, "节点") and has(m3, "过了一截")),
        ("清明没回苏州（M2 决定，M4 回顾）", has(m2, "清明") and has(m4, "清明没回")),
        ("父母苏州：物理老师 / 护士", has(m2, "物理") and has(m2, "护士") and has(m4, "苏州")),
        ("Docker hello-world 从 M2 留到 M5", has(m2, "hello-world") and has(m3, "hello-world") and has(m5, "hello-world")),
        ("年糕换粮：M2/M3 不敢换，M4 换了看兽医，M5 不换", has(m2, "不敢换") and has(m4, "兽医") and has(m5, "没换粮")),
        ("M3 不拧阈值，M4 还没再拧", has(m3, "拧") and has(m4, "没再拧")),
        ("M4 不看盘 / 血压，M5 便利贴还在", has(m4, "不看盘") and has(m4, "血压") and has(m5, "便利贴")),
        ("单细胞不是五月新任务", "新项目" not in " ".join(p["user"] for p in m3.values())),
    ]
    for label, ok in checks:
        print(" [%s] %s" % ("OK" if ok else "FAIL", label))

    print("\n=== leak (later facts in earlier months) ===")
    leaks = [
        ("M1 不应有 Docker/苏晚药企/面试", data["M1"], ["Docker", "药企", "面试邀约", "意向金"]),
        ("M2 不应有复现论文/买房/Seurat爆内存/面试", data["M2"], ["无法按原文复现", "意向金", "Seurat", "面试邀约", "gitignore"]),
        ("M3 不应有买房/兽医/面试", data["M3"], ["意向金", "兽医", "面试邀约", "样板间"]),
        ("M4 不应有 Seurat爆/Git仓库/面试", data["M4"], ["Seurat", "gitignore", "面试邀约"]),
        ("M5 不应有面试邀约", data["M5"], ["面试邀约"]),
    ]
    for label, turns, kws in leaks:
        blob = " ".join(p.get("user", "") + p.get("ai", "") for p in turns.values())
        hit = [k for k in kws if k in blob]
        print(" [%s] %s %s" % ("OK" if not hit else "LEAK " + str(hit), label, "" if not hit else hit))

    # dump compact json for canvas authors
    summary = {
        "turns": {n: len(data[n]) for n, _ in months},
        "deep": {n: [[b[0], b[-1], len(b)] for b in deep_map[n]] for n, _ in months},
        "continuity_ok": sum(1 for _, ok in checks if ok),
        "continuity_n": len(checks),
    }
    print("\nSUMMARY", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
