"""One-shot Ollama embedding integration test. Run: python tests/test_ollama_embedding.py"""
from __future__ import annotations

import asyncio
import sqlite3
import sys
import uuid
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for _p in (EMBER, EMBER / "core", EMBER / "stores", EMBER / "routers", EMBER / "wander"):
    sys.path.insert(0, str(_p))

from bucket_manager import BucketManager
from embedding_engine import EmbeddingEngine

SEP = "=" * 50


async def main() -> int:
    config_path = ROOT / "config.yaml"
    with open(config_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    config.setdefault("buckets_dir", str(ROOT / "buckets"))

    print(SEP)
    print("Step 1: Ollama 连通性")
    print(SEP)
    try:
        async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
            resp = await client.get("http://localhost:11434/api/tags")
            resp.raise_for_status()
            models = [m["name"] for m in resp.json().get("models", [])]
        print("OK - Ollama 在线")
        print("已安装模型:", ", ".join(models))
    except Exception as exc:
        print("FAIL - Ollama 不可达:", exc)
        return 1

    eng = EmbeddingEngine(config)
    print()
    print(SEP)
    print("Step 2: EmbeddingEngine 配置")
    print(SEP)
    print(f"enabled: {eng.enabled}")
    print(f"model: {eng.model}")
    print(f"base_url: {eng.base_url}")
    print(f"Ollama 直连: {eng.use_direct_http}")

    if eng.model not in models and not any(eng.model.split(":")[0] in m for m in models):
        print(f"WARN - config 模型 {eng.model!r} 不在 ollama list 中")

    print()
    print(SEP)
    print("Step 3: 生成向量")
    print(SEP)
    sample = "用户喜欢在周末烘焙 sourdough 酸种面包"
    vec = await eng._generate_embedding(sample)
    if not vec:
        print("FAIL - 无法生成向量")
        return 1
    print(f"OK - 维度 {len(vec)}, 前3值 {vec[:3]}")

    print()
    print(SEP)
    print("Step 4: 写入测试记忆 + embedding")
    print(SEP)
    bm = BucketManager(config, embedding_engine=eng)
    tag = uuid.uuid4().hex[:6]
    pairs = [
        (f"embed-{tag}-a", "用户喜欢在周末烘焙 sourdough 酸种面包，常研究发酵温度"),
        (f"embed-{tag}-b", "项目使用 Python FastAPI 构建 REST 接口与向量检索"),
        (f"embed-{tag}-c", "昨天在公园跑步五公里，配速每公里六分钟"),
    ]
    ids: list[str] = []
    for name, content in pairs:
        bid = await bm.create(content=content, tags=["embed-test"], importance=5, name=name)
        ok = await eng.generate_and_store(bid, content)
        ids.append(bid)
        print(f"  [{'OK' if ok else 'FAIL'}] {name} -> {bid}")

    print()
    print(SEP)
    print("Step 5: 语义检索 (search_similar)")
    print(SEP)
    queries = [
        ("酸种面包怎么做", f"embed-{tag}-a"),
        ("API 后端开发", f"embed-{tag}-b"),
        ("跑步锻炼", f"embed-{tag}-c"),
    ]
    vector_pass = True
    for query, expect_name in queries:
        hits = await eng.search_similar(query, top_k=8)
        top_id, sim = hits[0] if hits else (None, 0.0)
        bucket = await bm.get(top_id) if top_id else None
        top_name = (bucket or {}).get("metadata", {}).get("name")
        ok = top_name == expect_name
        vector_pass = vector_pass and ok
        mark = "OK" if ok else "FAIL"
        print(f'  [{mark}] "{query}" -> top={top_name} ({sim:.3f}), expect={expect_name}')

    print()
    print(SEP)
    print("Step 6: 混合检索 (hybrid_search)")
    print(SEP)
    for query, expect_name in queries:
        matches = await bm.hybrid_search(query, limit=5)
        top_name = matches[0].get("metadata", {}).get("name") if matches else None
        mark = "OK" if top_name == expect_name else "WARN"
        print(f'  [{mark}] "{query}" -> top={top_name}, expect={expect_name}')

    print()
    print(SEP)
    print("Step 7: DB 统计")
    print(SEP)
    conn = sqlite3.connect(eng.db_path)
    total = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
    for bid in ids:
        row = conn.execute(
            "SELECT length(embedding) FROM embeddings WHERE bucket_id=?", (bid,)
        ).fetchone()
        status = f"stored ({row[0]} bytes)" if row else "missing"
        print(f"  {bid}: {status}")
    conn.close()
    print(f"  总 embedding 数: {total}")

    print()
    print(SEP)
    print("Step 8: 清理测试数据")
    print(SEP)
    for bid in ids:
        await bm.delete(bid)
        eng.delete_embedding(bid)
        print(f"  deleted {bid}")

    print()
    print(SEP)
    if vector_pass:
        print("RESULT: 通过 - Ollama embedding 工作正常")
    else:
        print("RESULT: 失败 - 语义检索未命中预期（检查模型是否与旧向量混用）")
    print(SEP)
    return 0 if vector_pass else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
