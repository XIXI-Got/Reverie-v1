#!/usr/bin/env python3
"""评分参数扫描实验（2026-08-15 用户指令）：
- 命中率定义：top(n+1) 命中数 / n（n = ground-truth 数量）
- ① 正文整体子串加分扫描：bonus ∈ {0,10,20,30,40,50}（正文封顶=30），每查询命中率折线
- ② 正文封顶上限扫描：cap ∈ {25,30,35,40,45,50,55,60,None} × bonus ∈ {10,20,30,40,50}，总命中率折线
- 确定性验证：每组参数跑 5 次取均值（纯 fuzzy 检索确定性，结果应完全一致）
- 输出：JSON 数据 + CSV + 手写 SVG 折线图（无 matplotlib 依赖）
用法: python test/scan_score_params.py
"""
import json
import os
import sys
import statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-test-buckets")

from utils import load_config  # noqa: E402
from card_store import CardStore  # noqa: E402
import card_surfacing as cs  # noqa: E402
from card_surfacing import CardSurfacing, _card_searchable  # noqa: E402
from memory_match import expand_keywords, keywords_for_search, resolve_surfacing_match_mode  # noqa: E402

# ground-truth（与 retrieval_audit.py 一致：任务队列 3 张保留、周一计划 2 张保留）
GROUND_TRUTH = {
    "客户追加需求": ["card_4a59e1c0f", "card_e7d1dbcc8", "card_27d9528e9", "card_9a6b26b77", "card_dbbff57ef"],
    "接口联调风险": ["card_c60c46b68", "card_ed2b1366e", "card_ebb54d60d", "card_d0116237b"],
    "跑步减脂": ["card_d327ad854", "card_dff88fa2f", "card_38a90acd9"],
    "缓存层重构": ["card_2a59ba68f", "card_b2e30715d", "card_a92a7eadd"],
    "客户汇报会": ["card_7136eb84e"],
    "睡眠调整": ["card_e094dede0", "card_c4458ec1f", "card_432f0474f"],
    "日志改造": ["card_618cf368d", "card_e155ba301", "card_4f155e5e7"],
    "任务队列": ["card_4f155e5e7", "card_618cf368d", "card_e155ba301"],
    "甘特图关键路径": ["card_03d32e157", "card_8f1c20711"],
    "周一计划": ["card_7549f543e", "card_dbbff57ef"],
}
QUERIES = list(GROUND_TRUTH.keys())
OUT = os.path.join(ROOT, "test", "output", "scan_score_params")
os.makedirs(OUT, exist_ok=True)


def make_score(body_cap, body_exact_bonus):
    """参数化 _score_card：body_cap=正文逐词封顶（None=不限），body_exact_bonus=正文整体子串加分（不受 cap 约束）。"""
    def score_card(card, query, config, *, augmented=None):
        q = (query or "").strip()
        if not q:
            return 0
        mode = resolve_surfacing_match_mode(config)
        title = (card.get("title") or "").strip()
        kws = expand_keywords(keywords_for_search(q, mode), config)
        score = 0
        if title:
            title_l = title.lower()
            if len(q) >= 2 and q.lower() in title_l:
                score += 40
            for kw in kws:
                if not kw or len(kw) < 2:
                    continue
                if kw.lower() in title_l:
                    score += 15
        searchable = _card_searchable(card).lower()
        body_hits = sum(1 for kw in kws if kw and len(kw) >= 2 and kw.lower() in searchable)
        body_score = (body_hits * 5) if body_cap is None else min(body_hits * 5, body_cap)
        if body_exact_bonus and len(q) >= 2 and q.lower() in searchable:
            body_score += body_exact_bonus
        score += body_score
        if score == 0 and augmented and augmented != q:
            aug_kws = expand_keywords(keywords_for_search(augmented, mode), config)
            if any(kw and len(kw) >= 2 and kw.lower() in searchable for kw in aug_kws):
                score = max(score, 16)
        ref = card.get("ref")
        if ref:
            slug = cs.normalize_ref_slug(str(ref))
            for mention in cs.extract_ref_mentions(q):
                if cs.normalize_ref_slug(mention) == slug:
                    score += 80
        return score
    return score_card


def run_scan(body_cap, body_exact_bonus, cfg):
    """返回 {query: 命中率} 与总命中率。monkey-patch _score_card 复用真实 matching_cards 路径。"""
    orig = cs._score_card
    cs._score_card = make_score(body_cap, body_exact_bonus)
    try:
        surf = CardSurfacing(cfg)
        per_q = {}
        total_hit = 0
        total_gt = 0
        for q, gt in GROUND_TRUTH.items():
            scored = surf.matching_cards(q, limit=len(gt) + 1)
            top_ids = [str(c.get("id"))[:14] for _, c in scored]
            n = len(gt)
            hit = sum(1 for g in gt if any(g == i or i.startswith(g) for i in top_ids))
            per_q[q] = hit / n
        # 总命中率 = 各查询命中率简单平均（用户定义）
        return per_q, sum(per_q.values()) / len(per_q)
    finally:
        cs._score_card = orig


def svg_line_chart(title, xlabel, ylabel, x_vals, series, out_path, x_labels=None):
    """手写 SVG 折线图。series = [(name, color, [y...])]"""
    W, H, PAD_L, PAD_B, PAD_T, PAD_R = 900, 520, 70, 60, 40, 260
    x_min, x_max = min(x_vals), max(x_vals)
    y_max = 1.0
    def sx(x):
        if x_max == x_min:
            return PAD_L + (W - PAD_L - PAD_R) / 2
        return PAD_L + (x - x_min) / (x_max - x_min) * (W - PAD_L - PAD_R)
    def sy(y):
        return H - PAD_B - (y / y_max) * (H - PAD_T - PAD_B)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
             f'<rect width="{W}" height="{H}" fill="white"/>',
             f'<text x="{W/2}" y="24" font-size="16" text-anchor="middle" font-family="sans-serif">{title}</text>',
             f'<text x="{PAD_L-8}" y="{H-PAD_B+36}" font-size="12" text-anchor="end" font-family="sans-serif">{xlabel}</text>',
             f'<text x="14" y="{H/2}" font-size="12" text-anchor="middle" font-family="sans-serif" transform="rotate(-90 14 {H/2})">{ylabel}</text>']
    # 网格 + y 刻度
    for gy in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        parts.append(f'<line x1="{PAD_L}" y1="{sy(gy):.1f}" x2="{W-PAD_R}" y2="{sy(gy):.1f}" stroke="#e0e0e0" stroke-width="1"/>')
        parts.append(f'<text x="{PAD_L-6}" y="{sy(gy)+4:.1f}" font-size="11" text-anchor="end" font-family="sans-serif">{gy:.1f}</text>')
    # x 刻度
    for i, xv in enumerate(x_vals):
        label = x_labels[i] if x_labels else str(xv)
        parts.append(f'<text x="{sx(xv):.1f}" y="{H-PAD_B+16}" font-size="10" text-anchor="middle" font-family="sans-serif">{label}</text>')
    for name, color, ys in series:
        pts = " ".join(f"{sx(xv):.1f},{sy(y):.1f}" for xv, y in zip(x_vals, ys))
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2"/>')
        for xv, y in zip(x_vals, ys):
            parts.append(f'<circle cx="{sx(xv):.1f}" cy="{sy(y):.1f}" r="2.6" fill="{color}"/>')
    # 图例
    ly = PAD_T + 20
    for name, color, _ in series:
        parts.append(f'<line x1="{W-PAD_R+14}" y1="{ly}" x2="{W-PAD_R+44}" y2="{ly}" stroke="{color}" stroke-width="2"/>')
        parts.append(f'<text x="{W-PAD_R+50}" y="{ly+4}" font-size="11" font-family="sans-serif">{name}</text>')
        ly += 18
    parts.append("</svg>")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))


def main() -> int:
    cfg = load_config()
    store = CardStore(cfg)
    cards = store.list_all()
    print(f"[scan] 素材卡总数（含过滤前）: {len(cards)}", flush=True)

    # 确定性验证：每组参数跑 5 次取均值
    RUNS = 5

    # ① bonus 扫描（cap=30）
    caps_fixed = 30
    bonuses = [0, 10, 20, 30, 40, 50]
    bonus_scan = {}
    for b in bonuses:
        per_q_accum = {q: [] for q in QUERIES}
        total_accum = []
        for _ in range(RUNS):
            per_q, total = run_scan(caps_fixed, b, cfg)
            for q in QUERIES:
                per_q_accum[q].append(per_q[q])
            total_accum.append(total)
        bonus_scan[b] = {
            "per_query": {q: statistics.mean(per_q_accum[q]) for q in QUERIES},
            "total": statistics.mean(total_accum),
            "runs_identical": len(set(round(v, 6) for v in total_accum)) == 1,
        }
    print(f"[scan] ① bonus 扫描（cap={caps_fixed}）总命中率:", flush=True)
    for b in bonuses:
        print(f"   bonus={b:+3d}: total={bonus_scan[b]['total']:.3f} 确定性={bonus_scan[b]['runs_identical']}", flush=True)
    print("[scan] ① per-query 命中率（cap=30）:", flush=True)
    for q in QUERIES:
        vals = " ".join(f"{bonus_scan[b]['per_query'][q]:.2f}" for b in bonuses)
        print(f"   {q}: {vals}", flush=True)

    # ② cap 扫描（bonus ∈ {10,20,30,40,50}）
    caps = [25, 30, 35, 40, 45, 50, 55, 60, None]
    cap_scan = {}
    for b in (10, 20, 30, 40, 50):
        cap_scan[b] = {}
        for c in caps:
            totals = []
            for _ in range(RUNS):
                _, total = run_scan(c, b, cfg)
                totals.append(total)
            cap_scan[b][str(c)] = statistics.mean(totals)
    print("[scan] ② cap 扫描 总命中率（行=bonus，列=cap）:", flush=True)
    print("       cap: " + " ".join(f"{str(c):>6s}" for c in caps), flush=True)
    for b in (10, 20, 30, 40, 50):
        row = " ".join(f"{cap_scan[b][str(c)]:6.3f}" for c in caps)
        print(f"   bonus={b:+3d}: {row}", flush=True)

    # 保存数据
    data = {
        "ground_truth": GROUND_TRUTH,
        "bonus_scan": bonus_scan,
        "cap_scan": cap_scan,
        "params": {"runs": RUNS, "hit_definition": "top(n+1)命中数/n"},
    }
    with open(os.path.join(OUT, "scan_data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    # ① 图：x=bonus，每查询一条线
    series1 = [(q, cs.COLORS[i % len(cs.COLORS)] if hasattr(cs, "COLORS") else ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf"][i],
                [bonus_scan[b]["per_query"][q] for b in bonuses]) for i, q in enumerate(QUERIES)]
    svg_line_chart("① 正文整体子串加分扫描（cap=30, 命中率=top(n+1)/n）", "正文整体子串加分", "命中率",
                   bonuses, series1, os.path.join(OUT, "chart1_bonus_scan.svg"))

    # ② 图：x=cap（None 映射为 65 画图，标签 ∞），bonus 5 条线
    cap_x = [65 if c is None else c for c in caps]
    series2 = [(f"bonus+{b}", ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd"][i],
                [cap_scan[b][str(c)] for c in caps]) for i, b in enumerate((10, 20, 30, 40, 50))]
    svg_line_chart("② 正文封顶上限扫描（总命中率, 5 组 bonus）", "正文封顶上限", "总命中率",
                   cap_x, series2, os.path.join(OUT, "chart2_cap_scan.svg"),
                   x_labels=[str(c) if c else "∞" for c in caps])

    # CSV
    with open(os.path.join(OUT, "scan_results.csv"), "w", encoding="utf-8") as f:
        f.write("表① 正文整体子串加分扫描（cap=30）;查询;bonus+0;+10;+20;+30;+40;+50\n")
        for q in QUERIES:
            vals = ";".join(f"{bonus_scan[b]['per_query'][q]:.3f}" for b in bonuses)
            f.write(f";{q};{vals}\n")
        f.write("表① 总命中率;;" + ";".join(f"{bonus_scan[b]['total']:.3f}" for b in bonuses) + "\n")
        f.write("\n表② 正文封顶上限扫描（总命中率）;bonus;cap25;30;35;40;45;50;55;60;∞\n")
        for b in (10, 20, 30, 40, 50):
            vals = ";".join(f"{cap_scan[b][str(c)]:.3f}" for c in caps)
            f.write(f";bonus+{b};{vals}\n")

    print(f"[scan] 输出: {OUT}/ (scan_data.json, scan_results.csv, chart1_bonus_scan.svg, chart2_cap_scan.svg)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
