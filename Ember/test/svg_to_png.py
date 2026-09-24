#!/usr/bin/env python3
"""把 gate_scan.svg 的折线图用 Pillow 重绘为 PNG（模型/聊天可直接查看）。
复用 gate_scan.py 的布局常量，数据与 SVG 完全一致。
"""
import json
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "output", "t710")
FONT_PATH = r"C:\Windows\Fonts\simhei.ttf"

W, H, PL, PB, PT, PR = 860, 460, 70, 60, 44, 240
GATES = [0.45, 0.50, 0.55, 0.60, 0.65, 0.70]


def main() -> None:
    data = json.load(open(os.path.join(OUT, "gate_scan.json"), encoding="utf-8"))
    scan = data["scan"]
    test_ys = [s["test_rate"] for s in scan]
    ctrl_ys = [round(s["ctrl_surfaced"] / s["ctrl_total"], 4) for s in scan]

    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    f_title = ImageFont.truetype(FONT_PATH, 16)
    f_lab = ImageFont.truetype(FONT_PATH, 11)

    def sy(y):
        return H - PB - y * (H - PT - PB)

    def sx(i):
        return PL + i * (W - PL - PR) / (len(GATES) - 1)

    # 标题
    title = "门控扫描：test 事实浮现率（含事实卡的混合 norm ≥ 门控）"
    tw = d.textlength(title, font=f_title)
    d.text(((W - tw) / 2, 10), title, fill="black", font=f_title)

    # 横网格线 + y 轴刻度
    for gy in (0, 0.25, 0.5, 0.75, 1.0):
        y = sy(gy)
        d.line([(PL, y), (W - PR, y)], fill="#e8e8e8", width=1)
        t = f"{gy:.2f}"
        d.text((PL - 8 - d.textlength(t, font=f_lab), y - 6), t, fill="black", font=f_lab)

    # 竖网格线 + x 轴刻度
    for i, g in enumerate(GATES):
        x = sx(i)
        d.line([(x, PT), (x, H - PB)], fill="#eeeeee", width=1)
        t = f"{g:.2f}"
        d.text((x - d.textlength(t, font=f_lab) / 2, H - PB + 6), t, fill="black", font=f_lab)

    def draw_series(name, color, ys, legend_y):
        pts = [(sx(i), sy(y)) for i, y in enumerate(ys)]
        d.line(pts, fill=color, width=2)
        for (x, y) in pts:
            d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=color)
        lx = W - PR + 12
        d.line([(lx, legend_y), (lx + 30, legend_y)], fill=color, width=2)
        d.text((lx + 36, legend_y - 6), name, fill="black", font=f_lab)

    draw_series("test 浮现率", "#1f77b4", test_ys, PT + 16)
    draw_series("control 浮现率", "#ff7f0e", ctrl_ys, PT + 36)

    out = os.path.join(OUT, "gate_scan.png")
    img.save(out, "PNG")
    print(f"OK -> {out}")


if __name__ == "__main__":
    main()
