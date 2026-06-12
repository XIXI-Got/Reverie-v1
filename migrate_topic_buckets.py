#!/usr/bin/env python3
# ============================================================
# Topic-bucket migration: reclassify memories by topic/function,
# assign ref: slugs, archive casual noise, consolidate duplicates.
#
# Usage:
#   python migrate_topic_buckets.py              # dry-run (default)
#   python migrate_topic_buckets.py --apply      # execute changes
#   python migrate_topic_buckets.py --apply --dedup  # also run dedup engine
# ============================================================

from __future__ import annotations

import argparse
import asyncio
import glob
import os
import re
import shutil
import sys

import frontmatter

from utils import load_config

# Topic buckets (domain[0] drives directory layout)
TOPIC_BUCKETS: dict[str, dict] = {
    "规则讨论": {
        "keywords": [
            "规则", "限制", "边界", "拦截", "红线", "权限", "焊死", "擦边",
            "底层代码", "功能设计", "绕不过",
        ],
        "default_ref": "rule-tweak",
    },
    "编码游戏": {
        "keywords": [
            "密文", "加密", "解码", "密码", "情书", "暗号", "颜文字",
            "压缩包", "Unicode",
        ],
        "default_ref": "crypto-game",
    },
    "系统调整": {
        "keywords": [
            "记忆浮现", "浮现", "breath", "标签", "触发", "召回", "记忆系统",
            "检索", "阈值", "关联度", "向量", "surfacing",
        ],
        "default_ref": "memory-tuning",
    },
    "闲聊日常": {
        "keywords": [
            "碎碎念", "天气", "日常", "闲聊", "随便聊",
        ],
        "archive": True,
    },
}

# Named refs for key events (override default_ref when content matches)
NAMED_REFS: dict[str, list[str]] = {
    "love-letter": ["情书", "love-letter", "love letter", "表白", "爱心"],
    "rule-tweak": ["规则上锁", "规则调整", "rule-tweak", "规则上锁，底层"],
    "memory-tuning": ["记忆浮现", "浮现逻辑", "memory-tuning", "记忆系统重构"],
}


def sanitize_name(name: str, max_len: int = 40) -> str:
    n = re.sub(r'[<>:"/\\|?*\n\r]', "", (name or "").strip())
    return n[:max_len] if n else "未命名"


def classify_text(text: str) -> tuple[str, int, str | None]:
    """Return (topic, score, optional named ref)."""
    blob = (text or "").lower()
    best_topic = "闲聊日常"
    best_score = 0
    for topic, cfg in TOPIC_BUCKETS.items():
        score = sum(1 for kw in cfg["keywords"] if kw.lower() in blob)
        if score > best_score:
            best_score = score
            best_topic = topic

    named_ref = None
    for ref_slug, hints in NAMED_REFS.items():
        if any(h.lower() in blob for h in hints):
            named_ref = ref_slug
            break

    if best_score == 0 and "对话片段" in blob:
        best_topic = "闲聊日常"
    return best_topic, best_score, named_ref


def load_bucket(path: str) -> tuple[frontmatter.Post, str]:
    post = frontmatter.load(path)
    return post, post.content or ""


async def run_migration(apply: bool, run_dedup: bool) -> None:
    config = load_config()
    buckets_dir = config["buckets_dir"]
    dynamic_dir = os.path.join(buckets_dir, "dynamic")
    archive_dir = os.path.join(buckets_dir, "archive")

    files = sorted(glob.glob(os.path.join(dynamic_dir, "**", "*.md"), recursive=True))
    print(f"扫描 {len(files)} 个 dynamic 记忆文件\n")

    actions: list[dict] = []
    ref_assignments: dict[str, str] = {}  # ref -> bucket_id (first wins)

    for fpath in files:
        post, content = load_bucket(fpath)
        meta = post.metadata
        bid = meta.get("id", "")
        name = meta.get("name", "")
        full_text = f"{name}\n{content}"
        topic, score, named_ref = classify_text(full_text)
        cfg = TOPIC_BUCKETS[topic]
        action = {
            "path": fpath,
            "id": bid,
            "name": name,
            "topic": topic,
            "score": score,
            "archive": bool(cfg.get("archive")),
            "ref": named_ref or (None if cfg.get("archive") else cfg.get("default_ref")),
        }
        actions.append(action)

    # Plan ref uniqueness: prefer highest score per ref slug
    ref_candidates: dict[str, list[dict]] = {}
    for a in actions:
        if a["archive"] or not a["ref"]:
            continue
        ref_candidates.setdefault(a["ref"], []).append(a)
    for ref_slug, cands in ref_candidates.items():
        cands.sort(key=lambda x: x["score"], reverse=True)
        ref_assignments[ref_slug] = cands[0]["id"]

    # Report
    from collections import Counter
    counts = Counter(a["topic"] for a in actions)
    print("分类统计:")
    for topic, n in counts.items():
        print(f"  {topic}: {n}")
    print(f"\n将归档（闲聊日常等）: {sum(1 for a in actions if a['archive'])}")
    print(f"将设定 ref 标识: {len(ref_assignments)}")
    for ref_slug, bid in sorted(ref_assignments.items()):
        cand = next(a for a in actions if a["id"] == bid)
        print(f"  ref:{ref_slug} → {cand['name'][:50]} [{bid}]")

    if not apply:
        print("\n[DRY-RUN] 加 --apply 执行变更")
        return

    os.makedirs(archive_dir, exist_ok=True)
    changed = 0
    for a in actions:
        fpath = a["path"]
        post, _ = load_bucket(fpath)
        bid = post.metadata.get("id", "")

        if a["archive"]:
            rel = os.path.relpath(fpath, dynamic_dir)
            dest = os.path.join(archive_dir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            post.metadata["type"] = "archived"
            post.metadata["resolved"] = True
            post.metadata["domain"] = ["闲聊日常"]
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(frontmatter.dumps(post))
            if os.path.normpath(fpath) != os.path.normpath(dest):
                shutil.move(fpath, dest)
            print(f"  归档: {a['name'][:40]}")
            changed += 1
            continue

        new_domain = [a["topic"]]
        post.metadata["domain"] = new_domain
        if bid in ref_assignments.values():
            for ref_slug, ref_bid in ref_assignments.items():
                if ref_bid == bid:
                    post.metadata["ref"] = ref_slug
                    tags = list(post.metadata.get("tags") or [])
                    tag_ref = f"ref:{ref_slug}"
                    if tag_ref not in tags:
                        tags.append(tag_ref)
                    post.metadata["tags"] = tags
                    break

        # Clean round-based noise from name
        old_name = post.metadata.get("name", "")
        if "对话片段" in old_name or "第" in old_name and "轮" in old_name:
            short_topic = a["topic"]
            post.metadata["name"] = sanitize_name(f"{short_topic}·{bid[:6]}")

        with open(fpath, "w", encoding="utf-8") as f:
            f.write(frontmatter.dumps(post))

        primary = sanitize_name(new_domain[0])
        target_dir = os.path.join(dynamic_dir, primary)
        os.makedirs(target_dir, exist_ok=True)
        new_filename = f"{sanitize_name(post.metadata.get('name', bid))}_{bid}.md"
        dest = os.path.join(target_dir, new_filename)
        if os.path.normpath(fpath) != os.path.normpath(dest):
            shutil.move(fpath, dest)
        print(f"  → {a['topic']}: {post.metadata.get('name', bid)[:40]}")
        changed += 1

    print(f"\n完成 {changed} 项变更")

    if run_dedup:
        print("\n运行去重引擎…")
        from bucket_manager import BucketManager
        from embedding_engine import EmbeddingEngine
        from dehydrator import Dehydrator
        from dedup_engine import DedupEngine

        embed = EmbeddingEngine(config)
        bm = BucketManager(config, embedding_engine=embed)
        dehy = Dehydrator(config)
        dedup = DedupEngine(config, bm, embed, dehy)
        stats = await dedup.run_full_cycle()
        print(f"  去重: {stats}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Reclassify memories into topic buckets")
    parser.add_argument("--apply", action="store_true", help="Execute changes (default: dry-run)")
    parser.add_argument("--dedup", action="store_true", help="Run dedup after migration (requires --apply)")
    args = parser.parse_args()
    asyncio.run(run_migration(apply=args.apply, run_dedup=args.dedup))


if __name__ == "__main__":
    main()
