# -*- coding: utf-8 -*-
"""生成穿插填充：重写 prev_ai + 新增 filler，让 next_user 原文自然回答 filler_ai 的提问。
固定 prev_user / next_user / next_ai 原文不变；重写 prev_ai；新增 filler_user + filler_ai。
最终序列连续：prev_user → prev_ai → filler_user → filler_ai → next_user → next_ai
"""
import asyncio, json, os, sys, re
sys.stdout = __import__("io").TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))

from utils import load_config
from env_config import resolve_api_key
from openai import AsyncOpenAI

CORPUS = os.path.join(ROOT, "test", "data-t710", "corpus_710.json")
OUT = os.path.join(ROOT, "test", "data-t710", "filler_batch1.json")
OUT_MD = os.path.join(ROOT, "test", "data-t710", "filler_batch1.md")

SYSTEM = (
    "你是对话改写器。给定三段固定原文：\n"
    "  prev_user（前一轮用户发言，必须原样保留）\n"
    "  next_user（后一轮用户发言，必须原样保留）\n"
    "  next_ai（后一轮助手发言，必须原样保留）\n\n"
    "你要补全中间的三段，让整段对话连续自然。输出三段：\n"
    "  1. prev_ai：承接 prev_user 的助手发言。要点是「自然收尾」，不要提出 next_user 无法回答的新问题。\n"
    "  2. filler_user：新增的用户发言，回应 prev_ai，做自然过渡。\n"
    "  3. filler_ai：新增的助手发言，提出一个 next_user 原文恰好能自然回答的问题（或做 next_user 能自然承接的陈述）。\n\n"
    "关键约束：最终序列 prev_user → prev_ai → filler_user → filler_ai → next_user → next_ai 必须像真人连续对话；"
    "尤其 filler_ai 的提问要让 next_user 的回答显得顺理成章、问有所答。\n\n"
    "用户人设：林晓雨（可自称晓雨），杭州 SaaS UX 设计师，养橘猫豆豆，喜欢胶片摄影、跑步、手冲咖啡，住西溪。用户以「我」口吻。\n"
    "严格禁止：引入新人名/新事件/新项目/新数字/新日期/新承诺；与前后文事实矛盾；违背爱猫人设；复读原文。\n"
    "口语化、自然、简短（每段不超过40字）。\n"
    '只输出 JSON：{"prev_ai": "...", "filler_user": "...", "filler_ai": "..."}，不要其他文字。'
)


def load_slots():
    c = json.load(open(CORPUS, encoding="utf-8"))
    by_turn = {}
    for r in c["conversation"]:
        tn = int(r["turn"])
        role = str(r.get("role") or "")
        text = str(r.get("text") or "").strip()
        d = by_turn.setdefault(tn, {"user": "", "ai": ""})
        if role == "user":
            d["user"] = text
        elif role in ("ai", "assistant"):
            d["ai"] = text
    inj = set()
    for f in c["facts"] + c["control_facts"]:
        for t in (f.get("injected_at_turns") or []):
            if isinstance(t, (int, float)):
                inj.add(int(t))
    inj_sorted = sorted(inj)
    slots = []
    for i in range(len(inj_sorted) - 1):
        a, b = inj_sorted[i], inj_sorted[i + 1]
        if b - a >= 4:
            nt = a + 1
            if nt in inj:  # 保护：next 不能是注入轮
                continue
            slots.append({
                "after_turn": a,
                "before_turn": nt,
                "prev_user": by_turn.get(a, {}).get("user", ""),
                "next_user": by_turn.get(nt, {}).get("user", ""),
                "next_ai": by_turn.get(nt, {}).get("ai", ""),
            })
    return slots


async def main():
    cfg = load_config()
    ts = cfg.get("topic_slicing") or {}
    api_key = resolve_api_key(cfg)
    base_url = ts.get("base_url") or "https://api.deepseek.com/v1"
    model = ts.get("model", "deepseek-chat")
    client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=60.0)

    slots = load_slots()
    print("插入点:", len(slots), "model:", model, flush=True)

    sem = asyncio.Semaphore(4)

    async def gen(i, s):
        async with sem:
            prompt = (
                f"prev_user（固定）：{s['prev_user']}\n\n"
                f"next_user（固定）：{s['next_user']}\n\n"
                f"next_ai（固定）：{s['next_ai']}\n\n"
                "请输出 prev_ai / filler_user / filler_ai："
            )
            for attempt in range(3):
                try:
                    resp = await client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": SYSTEM},
                            {"role": "user", "content": prompt},
                        ],
                        max_tokens=160,
                        temperature=0.9,
                    )
                    raw = (resp.choices[0].message.content or "").strip()
                    m = re.search(r"\{.*\}", raw, re.S)
                    if m:
                        obj = json.loads(m.group(0))
                        pa = str(obj.get("prev_ai") or "").strip()
                        fu = str(obj.get("filler_user") or "").strip()
                        fa = str(obj.get("filler_ai") or "").strip()
                        if pa and fu and fa:
                            return i, pa, fu, fa
                except Exception as e:
                    if attempt == 2:
                        return i, "[ERR] " + str(e)[:80], "", ""
                    await asyncio.sleep(2)
            return i, "", "", ""

    tasks = [gen(i, s) for i, s in enumerate(slots)]
    results = await asyncio.gather(*tasks)

    out = []
    for i, pa, fu, fa in results:
        s = slots[i]
        out.append({
            "after_turn": s["after_turn"],
            "before_turn": s["before_turn"],
            "prev_user": s["prev_user"],
            "prev_ai": pa,
            "filler_user": fu,
            "filler_ai": fa,
            "next_user": s["next_user"],
            "next_ai": s["next_ai"],
        })
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    lines = ["# 填充语料清单（问答对重新绑定）", "",
             f"共 {len(out)} 条。prev_ai=重写 · filler=新增 · next=原文不变。", ""]
    for j, o in enumerate(out, 1):
        lines.append(f"## {j}. 插在 turn {o['after_turn']} 与 turn {o['before_turn']} 之间")
        lines.append(f"- prev_user: {o['prev_user']}")
        lines.append(f"- prev_ai（重写）: {o['prev_ai']}")
        lines.append(f"- **filler_user: {o['filler_user']}**")
        lines.append(f"- **filler_ai: {o['filler_ai']}**")
        lines.append(f"- next_user（原文）: {o['next_user']}")
        lines.append(f"- next_ai（原文）: {o['next_ai']}")
        lines.append("")
    open(OUT_MD, "w", encoding="utf-8").write("\n".join(lines))

    print("DONE ->", OUT, flush=True)
    print("DONE ->", OUT_MD, flush=True)
    print("\n=== 前 6 条预览 ===", flush=True)
    for j, o in enumerate(out[:6], 1):
        print("\n[%d] turn %d 与 %d 之间" % (j, o["after_turn"], o["before_turn"]))
        print("  prev_user: %s" % o["prev_user"][:36])
        print("  prev_ai:   %s" % o["prev_ai"][:36])
        print("  filler_user:%s" % o["filler_user"][:36])
        print("  filler_ai: %s" % o["filler_ai"][:36])
        print("  next_user: %s" % o["next_user"][:36])


asyncio.run(main())