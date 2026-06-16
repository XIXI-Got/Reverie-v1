#!/usr/bin/env python3
"""
prep_data.py — 将对话 + 事实数据整合成测试 loop 所需格式

使用方式：
  # 推荐：merged_dataset + 对话 .md
  python prep_data.py --merged merged_dataset.json \\
      --dialogues segment_01_dialogue.md segment_02_dialogue.md ... \\
      --output test_data.json

  # 兼容旧版：分段 facts JSON + 对话 .md
  python prep_data.py --segments segment_01_facts.json segment_02_facts.json ... \\
      --dialogues segment_01_dialogue.md segment_02_dialogue.md ... \\
      --output test_data.json
"""

import json
import re
import sys
import argparse
from collections import Counter


def parse_conversation(raw_text: str) -> list[dict]:
    """
    解析对话文本，格式：
      [1] 用户：...
      [1] AI：...
    返回 list of {"turn": int, "role": str, "text": str}
    """
    turns = []
    pattern = re.compile(r"\[(\d+)\]\s*(用户|AI|assistant|user)[：:]\s*(.+)", re.IGNORECASE)
    for line in raw_text.splitlines():
        m = pattern.match(line.strip())
        if m:
            role = "user" if m.group(2) in ("用户", "user") else "ai"
            turns.append({
                "turn": int(m.group(1)),
                "role": role,
                "text": m.group(3).strip(),
            })
    return turns


def load_dialogues(paths: list[str]) -> list[dict]:
    """从 .md 文件解析全部对话，按轮次去重排序。"""
    all_turns = []
    for path in paths:
        with open(path, "r", encoding="utf-8") as f:
            all_turns.extend(parse_conversation(f.read()))

    seen = set()
    deduped = []
    for t in sorted(all_turns, key=lambda x: (x["turn"], x["role"])):
        key = (t["turn"], t["role"])
        if key not in seen:
            seen.add(key)
            deduped.append(t)
    return deduped


def merge_from_segments(segment_files: list[str]) -> dict:
    """兼容旧版：从分段 facts JSON 提取 facts/control/traps。不包含 conversation。"""
    all_facts = []
    all_control = []
    all_traps = []

    for path in segment_files:
        with open(path, "r", encoding="utf-8") as f:
            seg = json.load(f)
        all_facts.extend(seg.get("facts", []))
        all_control.extend(seg.get("control_facts", []))
        all_traps.extend(seg.get("trap_queries", []))

    return {
        "facts":         all_facts,
        "control_facts": all_control,
        "trap_queries":  all_traps,
        "control_test_config": {},
    }


def merge_from_merged(merged_path: str) -> dict:
    """从 merged_dataset.json 提取所有结构化数据。"""
    with open(merged_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    return {
        "facts":                data.get("facts", []),
        "control_facts":        data.get("control_facts", []),
        "trap_queries":         data.get("trap_queries", []),
        "control_test_config":  data.get("control_test_config", {}),
    }


def validate_and_build(
    conversation: list[dict],
    facts: list[dict],
    control: list[dict],
    traps: list[dict],
    ctrl_cfg: dict,
    segment_files: list[str],
    dialogue_files: list[str],
) -> dict:
    """校验并组装最终输出。"""
    warnings = []

    # ── fact_id 唯一性 ──
    all_fact_ids = [f["fact_id"] for f in facts + control]
    duplicates = [fid for fid, cnt in Counter(all_fact_ids).items() if cnt > 1]
    if duplicates:
        msg = f"重复的 fact_id: {duplicates}"
        warnings.append(msg)
        print(f"[警告] {msg}")

    # ── trap_id 去重 ──
    seen_traps = set()
    deduped_traps = []
    for t in traps:
        if t.get("trap_id") not in seen_traps:
            seen_traps.add(t.get("trap_id"))
            deduped_traps.append(t)
    if len(deduped_traps) < len(traps):
        warnings.append(f"trap_queries 去重：{len(traps)} → {len(deduped_traps)}")
        print(f"[信息] trap_queries 去重：{len(traps)} → {len(deduped_traps)}")

    # ── 校验 fact 必填字段 ──
    for fc in facts + control:
        for key in ("fact_id", "query_template", "expected_keywords", "injected_at_turns"):
            if key not in fc:
                warnings.append(f"{fc.get('fact_id', '?')} 缺少字段 {key}")

    # ── 校验 injected_at_turns 范围 ──
    max_turn = max(t["turn"] for t in conversation) if conversation else 0
    for fc in facts + control:
        turns = fc.get("injected_at_turns", [])
        if isinstance(turns, (int, float)):
            turns = [int(turns)]
        for t in turns:
            if t < 1 or t > max_turn:
                warnings.append(f"{fc['fact_id']} 注入轮次 {t} 超出范围 1–{max_turn}")

    if warnings:
        print(f"\n[校验] {len(warnings)} 条警告：")
        for w in warnings:
            print(f"  • {w}")
    else:
        print("[校验] 全部通过")

    total_turns = max_turn

    return {
        "conversation":       conversation,
        "facts":              facts,
        "control_facts":      control,
        "trap_queries":       deduped_traps,
        "control_test_config": ctrl_cfg,
        "meta": {
            "total_turns":     total_turns,
            "total_facts":     len(facts),
            "total_control":   len(control),
            "total_traps":     len(deduped_traps),
            "segments":        segment_files,
            "dialogues":       dialogue_files,
            "warnings":        warnings,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="生成测试 loop 用的整合数据")
    parser.add_argument("--merged",   default="",     help="merged_dataset.json 路径（推荐）")
    parser.add_argument("--segments", nargs="*", default=[],
                        help="分段 facts JSON（兼容旧版，与 --dialogues 配合）")
    parser.add_argument("--dialogues", nargs="*", default=[],
                        help="对话 .md 文件路径（可多个，按顺序）")
    parser.add_argument("--output",   default="test_data.json", help="输出文件路径")
    args = parser.parse_args()

    if args.merged:
        # ── 推荐路径：merged + dialogues ──
        structured = merge_from_merged(args.merged)
        print(f"[来源] merged_dataset: {args.merged}")
    elif args.segments:
        # ── 兼容路径：segments + dialogues ──
        structured = merge_from_segments(args.segments)
        print(f"[来源] segments: {args.segments}")
    else:
        print("错误：需要 --merged 或 --segments + --dialogues")
        sys.exit(1)

    if not args.dialogues:
        print("错误：需要 --dialogues（对话 .md 文件）")
        sys.exit(1)

    conversation = load_dialogues(args.dialogues)
    print(f"[对话] {len(args.dialogues)} 个 .md 文件，解析 {len(conversation)} 条发言")

    data = validate_and_build(
        conversation=conversation,
        facts=structured["facts"],
        control=structured["control_facts"],
        traps=structured["trap_queries"],
        ctrl_cfg=structured.get("control_test_config", {}),
        segment_files=args.segments if not args.merged else [args.merged],
        dialogue_files=args.dialogues,
    )

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    m = data["meta"]
    ctrl = data.get("control_test_config", {})
    offsets = ctrl.get("default_offsets", []) if ctrl else []
    points = len(data["control_facts"]) * len(offsets) if offsets else "—"

    print(f"\n[完成] {m['total_turns']} 轮 | {m['total_facts']} test + {m['total_control']} control"
          f" | {m['total_traps']} traps | control 测试点 ~{points}")
    print(f"       输出：{args.output}")
