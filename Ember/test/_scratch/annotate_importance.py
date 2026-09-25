#!/usr/bin/env python3
"""T710 store 卡 importance 回填（优化方向 ④）：
只基于既有 title+summary 打 importance（1-10），不动 title/summary/labels，
避免再次重写摘要引入 LLM 随机性。缺 API key 时按内容启发式兜底。
用法: python test/annotate_importance.py
"""
import asyncio
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_store import CardStore  # noqa: E402
from env_config import resolve_api_key  # noqa: E402

BACKUP = os.path.join(ROOT, "test", "output", "t710", "importance_backup.json")
OUT = os.path.join(ROOT, "test", "output", "t710", "importance_result.json")

_IMPORTANCE_SYSTEM = """你是记忆重要度评分器。给定记忆卡的标题与摘要，输出 JSON：
{"importance": 6}
importance 为 1～10 的整数：
- 8～10：长期关键个人事实（名字、生日、住址、关系、决定、承诺、偏好、健康禁忌、纪念日）
- 5～7：中等信息（具体事件细节、安排、进展）
- 1～4：寒暄、过程性闲聊、一次性小事
只输出 JSON，不要解释。"""


def heuristic_importance(title: str, summary: str) -> int:
    blob = f"{title} {summary}"
    high_kw = ["名字", "叫", "生日", "住", "搬", "决定", "约定", "承诺", "必须",
               "结婚", "订婚", "婚礼", "纪念", "过敏", "禁忌", "忌口", "不吃",
               "存款", "工资", "职业", "工作", "地址", "电话", "家人", "爸妈",
               "父母", "女儿", "儿子", "宠物", "忌", "喜欢", "偏好"]
    low_kw = ["天气", "寒暄", "哈哈", "好的", "谢谢", "嗯", "哦", "顺便"]
    hi = sum(1 for k in high_kw if k in blob)
    lo = sum(1 for k in low_kw if k in blob)
    if hi >= 2 and lo == 0:
        return 8
    if hi >= 1:
        return 6
    if lo >= 2:
        return 3
    return 5


async def llm_importance(cfg: dict, title: str, summary: str) -> int | None:
    api_key = resolve_api_key(cfg)
    if not api_key:
        return None
    try:
        from openai import AsyncOpenAI

        ts = cfg.get("topic_slicing", {}) or {}
        base_url = str(ts.get("base_url") or cfg.get("dehydration", {}).get("base_url") or "https://api.deepseek.com/v1")
        model = str(ts.get("model") or cfg.get("dehydration", {}).get("model") or "deepseek-chat")
        client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=30.0)
        resp = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": _IMPORTANCE_SYSTEM},
                {"role": "user", "content": f"标题：{title}\n摘要：{summary}"},
            ],
            max_tokens=60,
            temperature=0.0,
            timeout=30.0,
        )
        raw = (resp.choices[0].message.content or "").strip()
        raw = raw.replace("```json", "").replace("```", "").strip()
        parsed = json.loads(raw)
        return max(1, min(10, int(parsed.get("importance") or 5)))
    except Exception:
        return None


async def main() -> int:
    cfg = load_config()
    store = CardStore(cfg)
    cards = store.list_all()
    targets = [c for c in cards if str(c.get("annotate_status") or "") == "done"
               and not isinstance(c.get("importance"), int)]
    print(f"[imp] 待回填 importance 卡: {len(targets)}", flush=True)

    backup = {c["id"]: c.get("importance") for c in targets}
    json.dump(backup, open(BACKUP, "w", encoding="utf-8"), ensure_ascii=False)

    rows = []
    llm_ok = heur = 0
    for i, c in enumerate(targets, 1):
        cid = c["id"]
        title = str(c.get("title") or "")
        summary = str(c.get("summary") or "")
        val = await llm_importance(cfg, title, summary)
        if val is None:
            val = heuristic_importance(title, summary)
            heur += 1
        else:
            llm_ok += 1
        c["importance"] = val
        store.save(c)
        rows.append({"id": cid, "importance": val, "source": "llm" if val is not None else "heur"})
        if i % 20 == 0 or i == len(targets):
            print(f"[imp] {i}/{len(targets)} (llm={llm_ok} heur={heur})", flush=True)

    json.dump(rows, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[imp] DONE llm={llm_ok} heur={heur} -> {OUT}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
