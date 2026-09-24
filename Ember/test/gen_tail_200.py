#!/usr/bin/env python3
"""生成 200 轮尾部强化对话（segment_07：婚礼后 honeymoon + Q3 剧情，turn 511-710）。
- 重构 Prompt B（原 reverie_test_prompts.md 已缺失）：按 README 人物/设定/风格规范
- 8 批 × 25 轮，deepseek-chat 生成；每批带剧情要点 + 新信息点 + 早期事实自然回顾点
- 输出 segment_07_dialogue.json（[{turn, role, text}]），不覆盖原 test_data.json
用法: python test/gen_tail_200.py
"""
import json
import os
import sys

from openai import OpenAI

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "stores"))

from dotenv import load_dotenv

load_dotenv(os.path.join(ROOT, ".env"), override=True)
OUT = os.path.join(ROOT, "test", "segment_07_dialogue.json")

# 人物与设定（摘自 reverie_memory_test/README.md）
SETUP = """角色设定：
- 用户：林晓雨（晓雨），杭州 SaaS 创业公司 UX 设计师，已升设计负责人（产品 OnboardLens）
- AI：长期记忆陪伴系统
- 周言：书店分店小经理，与晓雨已订婚（2025-09-20 河坊街）
- 姐姐：阿朗（姐夫），外甥女林予安（2025-07-08 出生）
- 宠物：猫"豆豆"（近期食欲下降看过医生）
- 婚礼：2026-05-17 西溪国宾馆花园（已办完）；6 月成都答谢宴
- 设备：海鸥 4B-1 胶片机、小米 14 Ultra、理光 205-E
- 住在杭州西溪湿地附近，骑车约 20 分钟到公司
"""

STYLE = """风格规范（严格遵循）：
1. 每轮 user 文本 15-50 字，信息密集、自然口语，不寒暄废话
2. 约 30% 轮次的 ai 回复为长回复（200-350 字），内容类型穿插：知识查询解答 / 观点讨论 / 长文本分析（延续前 6 段风格）
3. 每轮 {turn, role, text}，role ∈ {user, ai}，交替，共 25 轮
4. 剧情连续，人物言行符合设定；新信息自然嵌入对话，不刻意"记下来"
5. 输出纯 JSON 数组（不要 markdown 代码块）"""

BATCHES = [
    ("婚礼收尾+成都答谢", "婚礼刚办完的情绪、收尾杂事；成都答谢宴筹备（6月）、周言书店请假安排；晓雨开始收拾蜜月行李。新信息点：答谢宴定 6 月第二个周六、收到份子钱明细、周言升职消息。回顾点：自然提到婚礼当天的小米14 Ultra 隐形机位（老事实）。"),
    ("蜜月出发", "马尔代夫蜜月启程：航班、岛选择、潜水证咨询；与周言讨论蜜月拍照（海鸥 4B-1 胶片）。新信息点：蜜月岛名、出发日期、晓雨学会浮潜。回顾点：提到予安百日照（老事实）顺便发照片给姐姐。"),
    ("蜜月进行中", "蜜月日常：潜水、日出、海鲜过敏小插曲（与老事实「海鲜过敏晚宴」呼应）；晓雨远程处理一件工作急事。新信息点：蜜月里拍了 6 卷胶片、周言晒伤、决定明年再来。回顾点：自然聊到婚礼筹备时的踩坑（老事实）。"),
    ("回杭+新房+宝宝", "蜜月回来上班缓冲；新房软装布置（西溪附近）；予安成长里程碑（会翻身）；豆豆复查。新信息点：新房客厅定了柚木书架、予安会翻身、豆豆复查无大碍但换粮。回顾点：翻到蜜月前的工作排期卡（老事实）感慨时间快。"),
    ("Q3 工作启动", "设计负责人 Q3 规划：OnboardLens 2.0 迭代、设计系统落地；带新人的压力；与产品经理的观点讨论（AI 与 UX 边界）。新信息点：Q3 目标、团队扩到 6 人、设计系统命名「LensKit」。回顾点：提到产品记忆边界的老讨论（老事实）继续延伸。"),
    ("知识查询+观点讨论", "穿插多个小话题：宝宝睡眠知识、胶片冲洗、SQL 窗口函数（工作用）、暗黑模式默认值争论（延续老讨论）、记忆系统 metrics 该怎么定（自我指涉）。新信息点：晓雨开始写周报模板、给团队定复盘机制。回顾点：拿「记忆评估 metrics」老讨论对比新想法。"),
    ("宝宝里程碑+书店日常", "予安第一次翻身、周言书店夏日读书会策划；晓雨平衡工作与家庭；周末去书店帮忙。新信息点：读书会主题、予安体重、周言想开二店。回顾点：提到订婚时的承诺（老事实）与二店计划的关联。"),
    ("Q3 收尾+自然回顾", "Q3 复盘：设计系统落地效果、团队成长；计划十一旅行；多轮自然回顾早期事实（马尔代夫婚礼、宝宝出生、设备收藏）。新信息点：十一行程定厦门、LensKit 组件数破百、晓雨考虑学冲浪。收束语气轻松，不刻意总结。"),
]


def gen_batch(client, batch_idx: int, plot: str, prev_tail: list[dict], first_turn: int) -> list[dict]:
    prev_lines = "\n".join(
        f"{t['turn']} {t['role']}: {t['text'][:60]}" for t in prev_tail[-4:]
    ) or "（无前文，此为第一段）"
    prompt = f"""{SETUP}

{STYLE}

本批剧情（第 {batch_idx+1}/8 批，轮次 {first_turn}-{first_turn+24}）：
{plot}

前一批最后几轮（保持连贯）：
{prev_lines}

请生成本批 25 轮对话。输出格式必须是纯 JSON 数组，例如：
[{{"turn": {first_turn}, "role": "user", "text": "..."}}, {{"turn": {first_turn}, "role": "ai", "text": "..."}}]"""
    last_err = None
    for attempt in range(3):
        resp = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=6000,
            temperature=0.8,
            response_format={"type": "json_object"},
        )
        raw = (resp.choices[0].message.content or "").strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.startswith("json"):
                raw = raw[4:]
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as e:
            last_err = e
            prompt = prompt + f"\n\n上次输出 JSON 解析失败（{e}）。请严格输出合法 JSON 数组，所有文本内的双引号用中文引号「」代替，不要输出任何额外说明。"
            continue
        if isinstance(parsed, dict) and "turns" in parsed:
            parsed = parsed["turns"]
        if not isinstance(parsed, list):
            last_err = ValueError("输出不是数组")
            continue
        out = []
        for i, item in enumerate(parsed):
            out.append({
                "turn": first_turn + (i // 2),
                "role": str(item.get("role") or ("user" if i % 2 == 0 else "ai")),
                "text": str(item.get("text") or "").strip(),
            })
        t = first_turn
        fixed = []
        for item in out:
            item["turn"] = t
            fixed.append(item)
            if item["role"] == "ai":
                t += 1
        return fixed
    raise RuntimeError(f"批 {batch_idx+1} 生成失败: {last_err}")


def main() -> int:
    api_key = os.environ.get("REVERIE_API_KEY", "").strip()
    if not api_key:
        print("[gen] REVERIE_API_KEY 未配置", flush=True)
        return 1
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")
    all_turns = []
    for i, (title, plot) in enumerate(BATCHES):
        first = 511 + i * 25
        print(f"[gen] 批 {i+1}/8: {title} (turn {first}-{first+24})", flush=True)
        try:
            batch = gen_batch(client, i, plot, all_turns, first)
        except Exception as e:
            print(f"[gen] 批 {i+1} 失败: {e}", flush=True)
            return 1
        all_turns.extend(batch)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(all_turns, f, ensure_ascii=False, indent=1)
        print(f"[gen]  已写 {len(all_turns)} 条（本批 {len(batch)}）", flush=True)

    print(f"[gen] DONE -> {OUT}（共 {len(all_turns)} 条）", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
