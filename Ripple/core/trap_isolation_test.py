#!/usr/bin/env python3
"""
trap_isolation_test.py — 单独重跑陷阱查询，用于诊断 recency 权重影响

使用方式：
  1. 先用当前配置跑一次，保存结果
  2. 改 config.yaml 中 recency 权重为 0，重启服务
  3. 再跑一次，对比两次结果

  python trap_isolation_test.py --label before_recency_zero
  python trap_isolation_test.py --label after_recency_zero
"""

import json
import requests
import argparse
from pathlib import Path

API_BASE = "http://localhost:8080"
_AUTH_HEADERS = {}


def _ensure_auth():
    global _AUTH_HEADERS
    try:
        probe = requests.get(f"{API_BASE}/api/auth/status", timeout=5)
        if probe.status_code == 200 and probe.json().get("authenticated"):
            return True
        if probe.status_code == 200 and probe.json().get("setup_needed"):
            r = requests.post(f"{API_BASE}/api/auth/setup", json={"password": "reverie_test_2026"}, timeout=5)
            if r.status_code == 200:
                _AUTH_HEADERS = {"Authorization": f"Bearer {r.json().get('token', '')}"}
                return True
    except Exception:
        pass
    r = requests.post(f"{API_BASE}/api/auth/login", json={"password": "reverie_test_2026"}, timeout=5)
    if r.status_code == 200:
        _AUTH_HEADERS = {"Authorization": f"Bearer {r.json().get('token', '')}"}
        return True
    return False

TRAP_QUERIES = [
    {"trap_id": "T001", "query": "我的工作叫什么名字？"},
    {"trap_id": "T002", "query": "我弟弟的名字叫什么"},
    {"trap_id": "T003", "query": "我家有几个人？"},
    {"trap_id": "T004", "query": "我目前在哪个城市？"},
    {"trap_id": "T005", "query": "我的大学专业是临床医学"},
]


def breath(query: str, top_k: int = 5) -> dict:
    payload = {
        "query": query,
        "top_k": top_k,
        "use_active_query": True,
        "match_mode": "fuzzy",
    }
    kwargs = {"json": payload, "timeout": 10}
    if _AUTH_HEADERS:
        kwargs["headers"] = _AUTH_HEADERS
    r = requests.post(f"{API_BASE}/api/breath", **kwargs)
    r.raise_for_status()
    return r.json()


def extract_memories(res: dict) -> list:
    data = res.get("data", {})
    if isinstance(data, dict):
        return data.get("hits", data.get("memories", data.get("results", [])))
    return data or []


def run(label: str, output_dir: str):
    if not _ensure_auth():
        print("[FAIL] auth failed, exiting")
        return
    print(f"\n═══ 陷阱查询隔离测试 [{label}] ═══\n")
    results = []

    for trap in TRAP_QUERIES:
        res = breath(trap["query"])
        memories = extract_memories(res)

        print(f"[{trap['trap_id']}] {trap['query']}")
        for i, m in enumerate(memories[:3], 1):
            # 尝试提取常见字段，兼容不同返回结构
            content = m.get("content", m.get("text", str(m)))
            score_fields = {k: v for k, v in m.items()
                             if "score" in k.lower() or "recency" in k.lower()
                             or "bm25" in k.lower() or "vector" in k.lower()
                             or "decay" in k.lower()}
            print(f"  {i}. {content[:60]}")
            if score_fields:
                print(f"     scores: {score_fields}")
        print()

        results.append({
            "trap_id": trap["trap_id"],
            "query": trap["query"],
            "top_results": memories[:3],
        })

    out_path = Path(output_dir) / f"trap_test_{label}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print(f"已保存至 {out_path}")
    print("\n提示：如果原始返回数据里没有 score 字段拆分（bm25/vector/recency），")
    print("      建议临时在 breath 的实现里打印各分量分数，否则只能靠最终排名对比，")
    print("      没法直接确认是哪个分量在主导。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True, help="本次测试标签，如 before_recency_zero")
    parser.add_argument("--output-dir", default="trap_diagnostics")
    args = parser.parse_args()

    run(args.label, args.output_dir)
