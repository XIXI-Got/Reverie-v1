#!/usr/bin/env python3
"""检索审核清单（测试标准 v2，2026-08-15）：
1. 真实素材随机题（27 张 done 实义卡 + 8 张无状态卡素材）：
   - ground-truth 已人工标注（查询 → 正确答案卡 id 前缀，见 GROUND_TRUTH）
   - 判定 = top3 ∩ ground-truth 命中几张；输出命中明细供人工审核
2. 无词汇重叠对（embedding 价值验证基线）：减肥→减脂 / 失眠→睡眠（严格无重叠，关闭时预期 0）
3. 不做 chat_recall 自动评分
用法: python test/retrieval_audit.py
"""
import json
import os
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p0_1_slice_drive import BASE, OUT_DIR, _read_token, _relogin, _request  # noqa: E402

# ground-truth 标注（2026-08-15，基于 27 张 done 实义卡 + 8 张无状态卡的内容）
GROUND_TRUTH = {
    "客户追加需求": ["card_4a59e1c0f", "card_e7d1dbcc8", "card_27d9528e9", "card_9a6b26b77", "card_dbbff57ef",
                    "card_6b9fbafcd", "card_db2cd2697", "card_16d75c6cc"],  # +3 张 MCP hold 卡（内容=追加需求讨论，用户拍板补标）
    "接口联调风险": ["card_c60c46b68", "card_ed2b1366e", "card_ebb54d60d", "card_d0116237b"],
    "跑步减脂": ["card_d327ad854", "card_dff88fa2f", "card_38a90acd9"],
    "缓存层重构": ["card_2a59ba68f", "card_b2e30715d", "card_a92a7eadd"],
    "客户汇报会": ["card_7136eb84e"],
    "睡眠调整": ["card_e094dede0", "card_c4458ec1f", "card_432f0474f"],
    "日志改造": ["card_618cf368d", "card_e155ba301", "card_4f155e5e7"],
    "任务队列": ["card_4f155e5e7", "card_618cf368d", "card_e155ba301"],
    "甘特图关键路径": ["card_03d32e157", "card_8f1c20711"],
    "周一计划": ["card_7549f543e", "card_dbbff57ef"],  # 弱相关（无专属卡），审核时判定
}

QUERIES = list(GROUND_TRUTH.keys())
# 无词汇重叠对（embedding 价值验证；严格无共同词素）
NO_OVERLAP = [("减肥", "应命中减脂/减脂餐卡（无共同词，纯模糊预期 0 命中）"),
              ("失眠", "应命中睡眠调整类卡（无共同词，纯模糊预期 0 命中）")]


CARDS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "test", "data-test-buckets", "cards")


def card_face(cid: str) -> dict:
    """从本地 card store 拉完整卡面（title/summary/excerpt/labels），供人工审核。"""
    full = cid[:14]
    for fn in os.listdir(CARDS_DIR):
        if not fn.endswith(".json"):
            continue
        try:
            c = json.load(open(os.path.join(CARDS_DIR, fn), encoding="utf-8"))
        except Exception:
            continue
        if str(c.get("id") or "")[:14] == full:
            return {
                "title": c.get("title"),
                "category": c.get("category"),
                "labels": (c.get("topic_labels") or [])[:8],
                "summary": str(c.get("summary") or ""),
                "excerpt": (str(c.get("excerpt") or "")[:250] + ("…" if len(str(c.get("excerpt") or "")) > 250 else "")),
            }
    return {"title": "?", "summary": "(卡面未找到)", "labels": []}


def search_cards(q: str) -> dict:
    req = urllib.request.Request(
        BASE + "/api/cards/search?q=" + urllib.parse.quote(q),
        headers={"Authorization": "Bearer " + _read_token()},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def main() -> int:
    try:
        _request("/api/health")
    except Exception:
        _relogin()

    report = {"queries": [], "no_overlap_baseline": []}

    for q in QUERIES:
        gt = GROUND_TRUTH[q]
        d = search_cards(q)
        hits = list((d.get("data") or {}).get("results") or [])[:3]
        top3 = [{"id": h.get("id"), "score": h.get("score"), "source": h.get("source"),
                 "face": card_face(h.get("id") or "")} for h in hits]
        hit_ids = [h["id"][:14] for h in top3 if h["id"]]
        matched = [g for g in gt if any(g == i or i.startswith(g) for i in hit_ids)]
        row = {"query": q, "ground_truth": gt, "top3_hits": len(matched),
               "matched": matched, "total": (d.get("data") or {}).get("count", 0), "top3": top3}
        report["queries"].append(row)
        print(f"\n=== q={q}  ground-truth={len(gt)}  top3命中={len(matched)}/{len(gt)}  (total {row['total']})", flush=True)
        for i, h in enumerate(top3, 1):
            tag = "★命中" if any((h.get("id") or "")[:14].startswith(g) for g in gt) else ""
            f = h.get("face") or {}
            print(f"  top{i} [{h['score']:.2f} {h.get('source')}] {f.get('title')} {tag}", flush=True)
            print(f"      labels: {f.get('labels')}", flush=True)
            print(f"      summary: {f.get('summary')}", flush=True)
            print(f"      excerpt: {f.get('excerpt')}", flush=True)

    print("\n=== 无词汇重叠对（embedding 关闭基线，预期 0 命中）", flush=True)
    for q, note in NO_OVERLAP:
        d = search_cards(q)
        hits = list((d.get("data") or {}).get("results") or [])[:3]
        row = {"query": q, "note": note, "total": (d.get("data") or {}).get("count", 0),
               "top3": [{"id": h.get("id"), "score": h.get("score"), "title": h.get("title"),
                         "summary": (h.get("summary") or "")[:60]} for h in hits]}
        report["no_overlap_baseline"].append(row)
        print(f"  q={q}: {note} -> hits={row['total']}", flush=True)
        for h in row["top3"]:
            print(f"      {h['score']} {h['title'][:30]} | {h['summary'][:44]}", flush=True)

    total_gt = sum(len(GROUND_TRUTH[q]) for q in QUERIES)
    total_hit = sum(r["top3_hits"] for r in report["queries"])
    report["summary"] = {"queries": len(QUERIES), "gt_total": total_gt, "top3_gt_hits": total_hit}
    out = os.path.join(OUT_DIR, "retrieval_audit.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\n[audit] 合计：top3 命中 ground-truth {total_hit}/{total_gt} -> {out}（命中明细供人工审核）", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
