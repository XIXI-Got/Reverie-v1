# -*- coding: utf-8 -*-
"""Export * _pilot.json to wrap-friendly HTML."""
import json
import sys
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent


def export(stem: str, title: str) -> Path:
    src = HERE / f"{stem}.json"
    dst = HERE / f"{stem}.html"
    rows = json.loads(src.read_text(encoding="utf-8"))
    parts = [
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        f"<title>{escape(title)}</title><style>",
        "body{font-family:'Microsoft YaHei',sans-serif;max-width:42em;margin:24px auto;padding:0 20px 64px;line-height:1.75;font-size:16px;color:#222}",
        "h1{font-size:20px}.turn{margin:1.4em 0}.n{color:#888;font-size:13px;margin-bottom:.35em}",
        ".u,.a{margin:.25em 0;overflow-wrap:anywhere}.who{font-weight:600;margin-right:.4em}",
        ".u .who{color:#8a4b2f}.a .who{color:#2f5d8a}",
        "</style></head><body>",
        f"<h1>{escape(title)}</h1>",
    ]
    cur = None
    for r in rows:
        t, role, text = r["turn"], r["role"], r["text"]
        if t != cur:
            if cur is not None:
                parts.append("</div>")
            parts.append(f"<div class='turn' id='t{t}'><div class='n'>T{t}</div>")
            cur = t
        cls = "u" if role == "user" else "a"
        who = "她" if role == "user" else "它"
        parts.append(f"<p class='{cls}'><span class='who'>{who}</span>{escape(text)}</p>")
    parts.append("</div></body></html>")
    dst.write_text("".join(parts), encoding="utf-8")
    return dst


if __name__ == "__main__":
    print(export(sys.argv[1], sys.argv[2]))
