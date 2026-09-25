#!/usr/bin/env python3
"""查看失败陷阱的当前 top-5"""
import json
import urllib.parse
import urllib.request

tok = open("test/.test_token_t710", encoding="ascii").read().strip()
for q in ["我一般几点出门锻炼？", "我住过院吗？"]:
    req = urllib.request.Request(
        "http://127.0.0.1:1318/api/cards/search?q=" + urllib.parse.quote(q),
        headers={"Authorization": "Bearer " + tok})
    d = json.loads(urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "replace"))
    print(q, flush=True)
    for h in d["data"]["results"][:5]:
        print(f"  {h['id'][:12]} score={h['score']:.3f} src={h['source']} | {str(h['title'])[:36]}", flush=True)
