#!/usr/bin/env python3
# ============================================================
# Memory v2 migration: fragment buckets → dialogue chains + topic indexes.
#
# Usage:
#   python migrate_to_chains_v2.py              # dry-run
#   python migrate_to_chains_v2.py --apply      # execute
# ============================================================

from __future__ import annotations

import argparse
import glob
import os
import re
import shutil

import frontmatter

from chain_store import ChainStore
from topic_index import TopicIndexStore, DEFAULT_TOPICS
from utils import load_config, now_iso

ROUND_RE = re.compile(r"第\s*(\d+)\s*轮")
FRAGMENT_NAME_RE = re.compile(r"对话片段|第\d+轮")

TOPIC_FROM_DOMAIN = {
    "编码游戏": "编码游戏",
    "规则讨论": "规则讨论",
    "系统调整": "系统调整",
    "闲聊日常": "闲聊日常",
}


def _min_round(text: str, name: str) -> int:
    nums = [int(m.group(1)) for m in ROUND_RE.finditer(text or "")]
    nums += [int(m.group(1)) for m in ROUND_RE.finditer(name or "")]
    return min(nums) if nums else 9999


def _primary_topic(meta: dict) -> str:
    dom = (meta.get("domain") or ["未分类"])[0]
    return TOPIC_FROM_DOMAIN.get(str(dom), str(dom))


def _build_summary(nodes: list[dict], max_len: int = 400) -> str:
    bits = []
    for n in nodes[:8]:
        t = (n.get("content") or "").strip().replace("\n", " ")[:80]
        if t:
            bits.append(t)
    s = " → ".join(bits)
    return (s[:max_len] + "…") if len(s) > max_len else s


def _topic_pointer_ranges(nodes: list[dict]) -> dict[str, list[tuple[int, int]]]:
    """Group consecutive nodes with same primary topic into ranges."""
    ranges: dict[str, list[tuple[int, int]]] = {}
    if not nodes:
        return ranges
    cur_topic = nodes[0].get("topics", ["未分类"])[0]
    start = int(nodes[0]["index"])
    prev = start
    for n in nodes[1:]:
        idx = int(n["index"])
        topic = (n.get("topics") or ["未分类"])[0]
        if topic == cur_topic:
            prev = idx
            continue
        ranges.setdefault(cur_topic, []).append((start, prev))
        cur_topic = topic
        start = idx
        prev = idx
    ranges.setdefault(cur_topic, []).append((start, prev))
    return ranges


async def migrate(apply: bool) -> None:
    config = load_config()
    buckets_dir = config["buckets_dir"]
    dynamic_dir = os.path.join(buckets_dir, "dynamic")
    archive_frag = os.path.join(buckets_dir, "archive", "legacy-fragments")

    patterns = [
        os.path.join(dynamic_dir, "编码游戏", "*.md"),
        os.path.join(dynamic_dir, "规则讨论", "*.md"),
        os.path.join(dynamic_dir, "对话记录", "**", "*.md"),
    ]
    files: list[str] = []
    for p in patterns:
        files.extend(glob.glob(p, recursive=True))
    files = sorted(set(files))

    print(f"待合并碎片: {len(files)} 个\n")
    if not files:
        print("没有可迁移的碎片文件。")
        return

    entries: list[dict] = []
    for fpath in files:
        post = frontmatter.load(fpath)
        meta = post.metadata
        content = (post.content or "").strip()
        name = meta.get("name", "")
        rnd = _min_round(content, name)
        entries.append({
            "path": fpath,
            "meta": meta,
            "content": content,
            "name": name,
            "round": rnd,
            "id": meta.get("id", ""),
        })

    entries.sort(key=lambda x: (x["round"], x["name"]))

    nodes: list[dict] = []
    for i, e in enumerate(entries, start=1):
        meta = e["meta"]
        topic = _primary_topic(meta)
        nodes.append({
            "index": i,
            "topics": [topic],
            "valence": float(meta.get("valence", 0.5)),
            "arousal": float(meta.get("arousal", 0.3)),
            "importance": int(meta.get("importance", 5)),
            "content": e["content"],
            "legacy_bucket_id": e["id"],
            "legacy_name": e["name"],
            "source_round": e["round"] if e["round"] < 9999 else None,
        })

    chain = {
        "title": "DeepSeek 导入对话链（合并碎片）",
        "source": "migrate_to_chains_v2",
        "created": now_iso(),
        "summary": _build_summary(nodes),
        "nodes": nodes,
    }

    print(f"将生成 1 条对话链，共 {len(nodes)} 个节点")
    topic_ranges = _topic_pointer_ranges(nodes)
    for topic, ranges in topic_ranges.items():
        for s, e in ranges:
            ref = DEFAULT_TOPICS.get(topic, "")
            print(f"  话题索引 [{topic}] ref:{ref or '-'} → 节点 {s}-{e}")

    if not apply:
        print("\n[DRY-RUN] 加 --apply 执行")
        return

    cs = ChainStore(config)
    ts = TopicIndexStore(config)
    chain_id = cs.save(chain)
    print(f"\n已写入链: {chain_id}")

    for topic, ranges in topic_ranges.items():
        ref = DEFAULT_TOPICS.get(topic)
        for s, e in ranges:
            ts.add_pointer(topic, chain_id, s, e, ref=ref, label=topic)

    # love-letter: romantic / encoded confession nodes (e.g. I LOVE U)
    love_nodes = [
        int(n["index"]) for n in nodes
        if any(k in (n.get("content") or "") for k in ("I LOVE U", "HELLO", "情书"))
    ]
    if love_nodes:
        ts.add_pointer(
            "情书事件", chain_id, min(love_nodes), max(love_nodes),
            ref="love-letter", label="情书事件",
        )
        print(f"  话题索引 [情书事件] ref:love-letter → 节点 {min(love_nodes)}-{max(love_nodes)}")

    os.makedirs(archive_frag, exist_ok=True)
    for e in entries:
        src = e["path"]
        rel = os.path.relpath(src, dynamic_dir)
        dest = os.path.join(archive_frag, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.normpath(src) != os.path.normpath(dest):
            shutil.move(src, dest)
    print(f"已归档 {len(entries)} 个旧碎片 → archive/legacy-fragments/")

    # remove empty topic dirs
    for sub in ("编码游戏", "规则讨论", "对话记录"):
        d = os.path.join(dynamic_dir, sub)
        if os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
            print(f"已移除空目录 dynamic/{sub}/")


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate fragment buckets to v2 dialogue chains")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    import asyncio
    asyncio.run(migrate(apply=args.apply))


if __name__ == "__main__":
    main()
