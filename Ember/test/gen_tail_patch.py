#!/usr/bin/env python3
"""补生成批 5（Q3 工作启动，turn 611-635，缺 48 条）。
读取现有 segment_07_dialogue.json，用批 4 末尾做连贯、批 6 开头做衔接，重新生成批 5 并插回。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gen_tail_200 import SETUP, STYLE, BATCHES, gen_batch  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "test", "segment_07_dialogue.json")


def main() -> int:
    import os as _os
    from dotenv import load_dotenv
    from openai import OpenAI

    load_dotenv(os.path.join(ROOT, ".env"), override=True)
    api_key = _os.environ.get("REVERIE_API_KEY", "").strip()
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")

    data = json.load(open(OUT, encoding="utf-8"))
    print(f"[patch] 现有 {len(data)} 条", flush=True)

    # 找到批 4 末尾（turn 610 及以前）和批 6 开头（turn 636 起）
    tail4 = [t for t in data if t["turn"] <= 610][-4:]
    head6 = [t for t in data if t["turn"] >= 636][:2]
    plot = BATCHES[4][1]
    # 加入衔接提示：批 6 开头内容要能接上
    plot += f" 衔接提示：本批结束后应能自然接上后面这轮对话——turn 636 {head6[0]['role']}: {head6[0]['text'][:50]}"
    print(f"[patch] 补生成批 5（{plot[:50]}...）", flush=True)

    batch = gen_batch(client, 4, plot, tail4, first_turn=611)
    print(f"[patch] 生成 {len(batch)} 条", flush=True)
    if len(batch) < 40:
        print("[patch] 条数不足，放弃合并", flush=True)
        return 1

    # 插入：删除原 611-635 区间（2 条），插入新批
    keep = [t for t in data if not (611 <= t["turn"] <= 635)]
    keep.extend(batch)
    keep.sort(key=lambda t: (t["turn"], 0 if t["role"] == "user" else 1))
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(keep, f, ensure_ascii=False, indent=1)
    print(f"[patch] DONE -> {len(keep)} 条", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
