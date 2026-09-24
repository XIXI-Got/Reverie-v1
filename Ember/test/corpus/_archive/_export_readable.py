# -*- coding: utf-8 -*-
"""Export pilot JSON to multiline HTML + short-line Markdown (readable in Cursor)."""
import json
import sys
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "readable"
OUT.mkdir(exist_ok=True)

BREAKS = set("，。？！；、～")
WIDTH = 34


def wrap_zh(text: str, width: int = WIDTH) -> list[str]:
    lines, buf = [], ""
    for ch in text:
        buf += ch
        if len(buf) >= width and ch in BREAKS:
            lines.append(buf)
            buf = ""
    if buf:
        lines.append(buf)
    return lines or [""]


def load_rows(stem: str):
    return json.loads((HERE / f"{stem}.json").read_text(encoding="utf-8"))


def export_html(stem: str, title: str) -> Path:
    rows = load_rows(stem)
    lines = [
        "<!DOCTYPE html>",
        "<html lang='zh-CN'>",
        "<head>",
        "<meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        f"<title>{escape(title)}</title>",
        "<style>",
        "body { font-family: 'Microsoft YaHei', sans-serif; max-width: 40em;",
        "  margin: 24px auto; padding: 0 20px 64px; line-height: 1.8; font-size: 17px; color: #222; }",
        "h1 { font-size: 22px; }",
        ".turn { margin: 1.6em 0; padding-bottom: 0.4em; border-bottom: 1px solid #eee; }",
        ".n { color: #888; font-size: 13px; margin-bottom: 0.4em; }",
        "p { margin: 0.35em 0; overflow-wrap: anywhere; }",
        ".u { color: #5a2e1f; }",
        ".a { color: #1f3d5a; }",
        "</style>",
        "</head>",
        "<body>",
        f"<h1>{escape(title)}</h1>",
    ]
    cur = None
    for r in rows:
        t, role, text = r["turn"], r["role"], r["text"]
        if t != cur:
            if cur is not None:
                lines.append("</div>")
            lines.append(f"<div class='turn' id='t{t}'>")
            lines.append(f"<div class='n'>T{t}</div>")
            cur = t
        cls = "u" if role == "user" else "a"
        who = "她" if role == "user" else "它"
        lines.append(f"<p class='{cls}'><b>{who}</b>　{escape(text)}</p>")
    lines.append("</div>")
    lines.append("</body>")
    lines.append("</html>")
    dst = HERE / f"{stem}.html"
    dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dst


def export_md(stem: str, title: str) -> Path:
    rows = load_rows(stem)
    out = [f"# {title}", ""]
    cur = None
    for r in rows:
        t, role, text = r["turn"], r["role"], r["text"]
        if t != cur:
            out.append(f"## T{t}")
            out.append("")
            cur = t
        who = "她" if role == "user" else "它"
        out.append(f"**{who}**")
        out.append("")
        out.extend(wrap_zh(text))
        out.append("")
    dst = OUT / f"{stem}.md"
    dst.write_text("\n".join(out) + "\n", encoding="utf-8")
    return dst


TITLES = {
    "M1_pilot": "沈砚 · 三月试点",
    "M2_pilot": "沈砚 · 四月试点",
    "M3_pilot": "沈砚 · 五月试点",
    "M4_pilot": "沈砚 · 六月试点",
    "M5_pilot": "沈砚 · 七月试点",
    "M6_pilot": "沈砚 · 八月试点",
    "M7_pilot": "沈砚 · 九月试点",
    "M8_pilot": "沈砚 · 十月试点",
    "M9_pilot": "沈砚 · 十一月试点",
    "M10_pilot": "沈砚 · 十二月试点",
    "M11_pilot": "沈砚 · 一月试点",
    "M12_pilot": "沈砚 · 二月试点",
    "M12_tail": "沈砚 · 二月后备用",
}


if __name__ == "__main__":
    stems = sys.argv[1:] or list(TITLES)
    for stem in stems:
        title = TITLES.get(stem, stem)
        src = HERE / f"{stem}.json"
        if not src.exists():
            print("skip", stem)
            continue
        print(export_html(stem, title))
        print(export_md(stem, title))
