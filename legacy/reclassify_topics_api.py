#!/usr/bin/env python3
# ============================================================
# LLM topic-bucket reclassification (metadata only — body unchanged).
#
# Targets imported chat chunks and other dynamic memories; assigns
# topic domain, ref slug, tags, and short title. Does NOT edit content.
#
# Usage:
#   python reclassify_topics_api.py                    # dry-run
#   python reclassify_topics_api.py --apply            # write + move files
#   python reclassify_topics_api.py --apply --scope 对话记录
#   python reclassify_topics_api.py --apply --all      # all dynamic/**/*.md
# ============================================================

from __future__ import annotations

import argparse
import asyncio
import glob
import json
import os
import re
import shutil

import frontmatter
from openai import AsyncOpenAI

TOPIC_PROMPT = """你是一个记忆库分类器。根据文本内容，将记忆归入「话题桶」并输出元数据。
**不要改写或摘要正文**——你只负责分类标签。

话题桶（domain 必须从中选 1 个作为主 domain[0]）：
- 规则讨论：系统限制、边界、红线、权限、规则调整
- 编码游戏：密文、编码、暗号、互动梗、浪漫事件
- 系统调整：记忆浮现、检索逻辑、标签/触发机制、Reverie 配置
- 闲聊日常：轻松闲聊、无长期价值的片段（应归档倾向）

可选 ref 标识（仅当内容明确匹配时填写，否则 null）：
- love-letter：情书/浪漫暗号/加密表白事件
- rule-tweak：规则边界讨论
- memory-tuning：记忆系统/浮现机制调整
- crypto-game：加密互动游戏主线

输出纯 JSON：
{
  "topic": "规则讨论|编码游戏|系统调整|闲聊日常",
  "ref": "love-letter|null",
  "archive": false,
  "tags": ["标签1", "标签2"],
  "suggested_name": "12字以内标题",
  "valence": 0.5,
  "arousal": 0.3,
  "importance": 5
}

archive=true 表示建议归档（闲聊日常且不值得保留）。
importance 1-10。"""


def sanitize_name(name: str, max_len: int = 40) -> str:
    n = re.sub(r'[<>:"/\\|?*\n\r]', "", (name or "").strip())
    return n[:max_len] if n else "未命名"


def resolve_dynamic_dir() -> str:
    from env_config import get_env
    from utils import load_config

    env_dir = get_env("REVERIE_BUCKETS_DIR").strip()
    base = env_dir or load_config()["buckets_dir"]
    return os.path.join(base, "dynamic")


async def classify_one(client: AsyncOpenAI, model: str, text: str) -> dict | None:
    try:
        resp = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": TOPIC_PROMPT},
                {"role": "user", "content": text[:3500]},
            ],
            max_tokens=320,
            temperature=0.1,
        )
        raw = (resp.choices[0].message.content or "").strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        return json.loads(raw)
    except Exception as e:
        print(f"    API/parse error: {e}")
        return None


async def run(scope: str | None, all_dynamic: bool, apply: bool) -> None:
    from env_config import resolve_api_key
    from utils import load_config

    cfg = load_config()
    dehy = cfg.get("dehydration", {})
    api_key = resolve_api_key(cfg)
    if not api_key:
        print("错误: 未配置 REVERIE_API_KEY，无法运行 LLM 分类")
        return

    client = AsyncOpenAI(
        api_key=api_key,
        base_url=dehy.get("base_url", "https://api.deepseek.com/v1"),
        timeout=90.0,
    )
    model = dehy.get("model", "deepseek-chat")

    dynamic_dir = resolve_dynamic_dir()
    archive_dir = os.path.join(os.path.dirname(dynamic_dir), "archive")

    if all_dynamic:
        pattern = os.path.join(dynamic_dir, "**", "*.md")
    elif scope:
        pattern = os.path.join(dynamic_dir, scope, "**", "*.md")
        if not glob.glob(pattern):
            pattern = os.path.join(dynamic_dir, scope, "*.md")
    else:
        pattern = os.path.join(dynamic_dir, "对话记录", "**", "*.md")

    files = sorted(glob.glob(pattern, recursive=True))
    print(f"扫描 {len(files)} 个文件 (apply={apply})\n")

    for fpath in files:
        basename = os.path.basename(fpath)
        post = frontmatter.load(fpath)
        meta = post.metadata
        bid = meta.get("id", "")
        name = meta.get("name", "")
        body = (post.content or "").strip()
        full_text = f"当前标题: {name}\n当前domain: {meta.get('domain')}\n\n{body}"

        result = await classify_one(client, model, full_text)
        if not result:
            print(f"  SKIP {basename}")
            continue

        topic = str(result.get("topic") or "闲聊日常").strip()
        ref_raw = result.get("ref")
        ref = None
        if ref_raw and str(ref_raw).lower() not in ("null", "none", ""):
            ref = str(ref_raw).strip().lower().removeprefix("ref:")
        archive = bool(result.get("archive")) or topic == "闲聊日常"
        tags = [str(t) for t in (result.get("tags") or [])[:8]]
        if ref and f"ref:{ref}" not in tags:
            tags.append(f"ref:{ref}")
        new_name = sanitize_name(result.get("suggested_name") or name)
        importance = max(1, min(10, int(result.get("importance", meta.get("importance", 5)))))
        valence = max(0.0, min(1.0, float(result.get("valence", meta.get("valence", 0.5)))))
        arousal = max(0.0, min(1.0, float(result.get("arousal", meta.get("arousal", 0.3)))))

        action = "归档" if archive else f"→ {topic}"
        ref_s = f" ref:{ref}" if ref else ""
        print(f"  {action}{ref_s}  {new_name[:36]}  [{bid}]")

        if not apply:
            continue

        if archive:
            post.metadata["type"] = "archived"
            post.metadata["resolved"] = True
            post.metadata["domain"] = ["闲聊日常"]
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(frontmatter.dumps(post))
            rel = os.path.relpath(fpath, dynamic_dir)
            dest = os.path.join(archive_dir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.normpath(fpath) != os.path.normpath(dest):
                shutil.move(fpath, dest)
            continue

        post.metadata["domain"] = [topic]
        post.metadata["tags"] = tags
        post.metadata["name"] = new_name
        post.metadata["importance"] = importance
        post.metadata["valence"] = valence
        post.metadata["arousal"] = arousal
        if ref:
            post.metadata["ref"] = ref
        elif "ref" in post.metadata and not ref:
            del post.metadata["ref"]

        with open(fpath, "w", encoding="utf-8") as f:
            f.write(frontmatter.dumps(post))

        target_dir = os.path.join(dynamic_dir, sanitize_name(topic, 20))
        os.makedirs(target_dir, exist_ok=True)
        dest = os.path.join(target_dir, f"{new_name}_{bid}.md")
        if os.path.normpath(fpath) != os.path.normpath(dest):
            shutil.move(fpath, dest)

    if not apply:
        print("\n[DRY-RUN] 加 --apply 写入变更（仅改 frontmatter + 移动，正文不变）")


def main() -> None:
    parser = argparse.ArgumentParser(description="LLM topic-bucket reclassification")
    parser.add_argument("--apply", action="store_true", help="Write changes (default: dry-run)")
    parser.add_argument("--scope", type=str, default=None, help="Subdir under dynamic/, e.g. 对话记录")
    parser.add_argument("--all", action="store_true", help="Process all dynamic/**/*.md")
    args = parser.parse_args()
    asyncio.run(run(scope=args.scope, all_dynamic=args.all, apply=args.apply))


if __name__ == "__main__":
    main()
