"""
导入 DeepSeek 对话.txt → 创建记忆 bucket 用于性能测试
跳过已思考内容，只保留我/DeepSeek 对话轮次
"""
import os
import sys
import re
import asyncio

# 确保能 import 项目模块
sys.path.insert(0, os.path.dirname(__file__))

from bucket_manager import BucketManager
from utils import load_config

CONFIG = load_config()
BUCKET_MGR = BucketManager(CONFIG)


def parse_ds_chat(filepath: str) -> list[dict]:
    """解析 对话.txt 格式 → [{"role": "user"|"assistant", "content": str, "round": int}]"""
    with open(filepath, "r", encoding="utf-8") as f:
        text = f.read()

    turns = []
    rounds = re.split(r'\n---+\n', text)
    round_num = 0

    for block in rounds:
        block = block.strip()
        if not block:
            continue
        round_num += 1

        if "已按顺序提取" in block or "以下是完整标注" in block:
            continue

        lines = block.split("\n")
        current_role = None
        current_lines = []
        skip_thinking = False

        for line in lines:
            line = line.rstrip()
            if not line:
                if current_lines and not skip_thinking:
                    content = "\n".join(current_lines).strip()
                    if content:
                        turns.append({
                            "role": current_role,
                            "content": content,
                            "round": round_num,
                        })
                    current_lines = []
                    skip_thinking = False
                continue

            if re.match(r'^我[：:]', line) or re.match(r'^我\s*[：:]', line):
                if current_lines and not skip_thinking:
                    content = "\n".join(current_lines).strip()
                    if content and current_role:
                        turns.append({
                            "role": current_role,
                            "content": content,
                            "round": round_num,
                        })
                    current_lines = []
                current_role = "user"
                skip_thinking = False
                content = re.sub(r'^我\s*[：:]\s*', '', line)
                if content:
                    current_lines.append(content)
            elif re.match(r'^DeepSeek[：:]', line):
                if current_lines and not skip_thinking:
                    content = "\n".join(current_lines).strip()
                    if content and current_role:
                        turns.append({
                            "role": current_role,
                            "content": content,
                            "round": round_num,
                        })
                    current_lines = []
                current_role = "assistant"
                skip_thinking = False
                content = re.sub(r'^DeepSeek\s*[：:]\s*', '', line)
                if content:
                    current_lines.append(content)
            elif re.match(r'^已思考[：:]', line):
                skip_thinking = True
                current_lines = []
                current_role = None
            elif "本回答由 AI 生成" in line:
                continue
            elif skip_thinking:
                continue
            elif current_role and not skip_thinking:
                current_lines.append(line)

        if current_lines and not skip_thinking and current_role:
            content = "\n".join(current_lines).strip()
            if content:
                turns.append({
                    "role": current_role,
                    "content": content,
                    "round": round_num,
                })

    return turns


def chunk_turns(turns: list[dict], chars_per_chunk: int = 800) -> list[str]:
    chunks = []
    current_lines = []
    current_chars = 0

    for turn in turns:
        label = "用户" if turn["role"] == "user" else "DeepSeek"
        line = f"[{label}，第{turn['round']}轮] {turn['content']}"

        if current_chars + len(line) > chars_per_chunk and current_lines:
            chunks.append("\n\n".join(current_lines))
            current_lines = []
            current_chars = 0

        current_lines.append(line)
        current_chars += len(line)

    if current_lines:
        chunks.append("\n\n".join(current_lines))

    return chunks


async def import_as_memories(chunks: list[str]):
    created = 0
    errors = 0
    skipped = 0

    for i, chunk in enumerate(chunks):
        if not chunk.strip():
            skipped += 1
            continue

        title = chunk[:30].replace("\n", " ").strip()
        if len(title) > 30:
            title = title[:27] + "..."

        try:
            bucket_id = await BUCKET_MGR.create(
                content=chunk,
                name=f"对话片段{i+1}: {title}",
                domain=["对话记录"],
                tags=["DeepSeek", "导入测试"],
                importance=3,
                valence=0.5,
                arousal=0.2,
            )
            created += 1
            if (i + 1) % 20 == 0:
                print(f"  已导入 {i+1}/{len(chunks)} ...")
        except Exception as e:
            errors += 1
            print(f"  [ERROR] chunk {i}: {e}")

    print(f"\n导入完成: 创建 {created} 条, 跳过 {skipped}, 错误 {errors}")


async def main():
    filepath = r"C:\Users\hehe\Desktop\对话.txt"
    if not os.path.exists(filepath):
        print(f"找不到文件: {filepath}")
        return

    print(f"读取文件: {filepath}")
    turns = parse_ds_chat(filepath)
    print(f"解析出 {len(turns)} 个对话轮次")

    user_turns = sum(1 for t in turns if t["role"] == "user")
    assistant_turns = sum(1 for t in turns if t["role"] == "assistant")
    print(f"  用户: {user_turns} 轮, DeepSeek: {assistant_turns} 轮")

    chunks = chunk_turns(turns, chars_per_chunk=800)
    print(f"切分为 {len(chunks)} 个记忆块")

    await import_as_memories(chunks)


if __name__ == "__main__":
    asyncio.run(main())
