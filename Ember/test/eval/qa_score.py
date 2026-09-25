# -*- coding: utf-8 -*-
"""QA gold + window scoring.

Mixed standard (not card-id, not 1Q=1turn):

  turn_score     = gold turns recovered (turn_id overlap, or gold quote
                   substring in the window)
  keyword_score  = keyword-groups hit in the *recalled original text*
                   (a word like「柯基」may appear in more than one turn;
                   any occurrence in the window counts)
  combined       = 0.5 * turn + 0.5 * keyword  (non-association)
                   association: 1 if every required keyword group hits,
                   else 0. optional_keywords do not block pass; turns
                   are not gold.

sentence_score is kept as a diagnostic (gold spans in the window).

Temporal questions score card + time, not event keywords:
  time_score = month-token hit in the window, or 1 if the gold turn
               was recovered (that turn already carries the month).
  combined   = 0.5 * turn + 0.5 * time
  Gold month tokens come from the answer (九月 / 九月份), not 作息/晨跑.

"""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Any

_EVAL_DIR = os.path.dirname(os.path.abspath(__file__))
_TEST_DIR = os.path.dirname(_EVAL_DIR)
sys.path.insert(0, _TEST_DIR)
from _paths import DATA_DIR  # noqa: E402

CORPUS = os.path.join(DATA_DIR, "corpus")
MARKS = os.path.join(DATA_DIR, "marks")
MONTHS = [f"M{i}" for i in range(1, 13)]

# fact_id → list of alias groups. Each group must appear in cited evidence.
FACT_KEYWORDS: dict[str, list[list[str]]] = {
    "F_M1_01": [["大学"], ["四年"], ["建筑"]],
    "F_M1_02": [["柯基"], ["年糕"], ["四岁"], ["肠胃"]],
    "F_M1_03": [["顾明澜"], ["林知夏"], ["插画"]],
    "F_M1_04": [["王教授"], ["单细胞"]],
    "F_M1_05": [["博士后", "博后"], ["公司", "工业界", "找工作"], ["没想清楚", "搁着", "先搁", "没有着落", "稳定", "没想好", "还没想好"]],
    "F_M1_06": [["科幻"], ["《降临》", "降临"]],
    "F_M1_07": [["老海鸥", "海鸥"], ["晾衣杆", "胶片"]],
    "F_M1_08": [["浦东"], ["租"]],
    "F_M1_09": [["浅烘"], ["水温", "烫", "闷"]],
    "F_M2_01": [["陈嘉树"], ["工业界", "后端"]],
    "F_M2_02": [["苏晚"], ["药企", "临床"]],
    "F_M2_03": [["苏州"], ["物理"], ["护士"]],
    "F_M2_04": [["Docker", "SQL"], ["自学", "教程", "官方", "查询"]],
    "F_M2_05": [["加班", "晚归", "改图", "工地"], ["建筑", "项目", "立面", "图纸", "阴影"]],
    "F_M2_06": [["下棋"], ["爸", "爸爸"]],
    "F_M3_01": [["单细胞"], ["生信", "差异", "批次"]],
    "F_M3_02": [["复现"], ["坑", "走不通", "阈值", "版本"], ["簇", "对不上", "图"]],
    "F_M3_03": [["可重复", "可复现", "别人也能", "走通", "复刻"]],
    "F_M3_04": [["顾小满", "小满"], ["看", "数据", "卡住"], ["师妹"]],
    "F_M3_05": [["学术"], ["想"]],
    "F_M4_01": [["买房", "房子", "车票", "车站"], ["苏州", "爸", "爸爸", "妈", "妈妈"]],
    "F_M4_02": [["定", "结婚", "婚"], ["烦"]],
    "F_M4_03": [["换粮", "低敏"], ["兽医"], ["肚子", "便", "肠胃"]],
    "F_M4_04": [["买房", "房子"], ["贵", "租"]],
    "F_M4_05": [["妈妈", "母亲"], ["身体", "复查"]],
    "F_M4_06": [["游"], ["泳池", "游泳"], ["太阳"]],
    "F_M5_01": [["Seurat", "矩阵"], ["内存", "爆", "对象"]],
    "F_M5_02": [["Git"], ["脚本"]],
    "F_M5_03": [["江澈"], ["Python", "pandas", "文档"], ["师弟"]],
    "F_M5_04": [["陈嘉树"], ["科研", "工程", "栈"]],
    "F_M5_05": [["文章"], ["羡慕"]],
    "F_M5_06": [["生物"], ["生信", "转"], ["Scanpy", "Seurat"]],
    "F_M6_01": [["面试邀约", "邀约"], ["链接"]],
    "F_M6_02": [["陈嘉树"], ["利弊", "利的", "弊的"]],
    "F_M6_03": [["苏晚"], ["下班就是下班", "药企", "待遇"]],
    "F_M6_04": [["陆衍"], ["支持"]],
    "F_M6_05": [["手头", "手上", "项目", "分块"], ["链接", "不点", "放着", "没想好", "接受", "下定决心"]],
    "F_M6_06": [["太阳", "烈日", "晒"], ["热", "树荫"]],
    "F_M7_01": [["结婚", "办证"], ["不急"]],
    "F_M7_02": [["领养", "养小孩", "生育", "小孩"], ["林知夏", "顾明澜"]],
    "F_M7_03": [["阶段"], ["感慨", "地铁"]],
    "F_M7_04": [["顾小满"], ["进展", "条带", "扩增"]],
    "F_M7_05": [["晨跑", "跑步", "出去跑"], ["作息"]],
    "F_M8_01": [["包"], ["开源"]],
    "F_M8_02": [["审稿"], ["改"]],
    "F_M8_03": [["导师", "王教授"], ["期望", "压力"]],
    "F_M8_04": [["江澈"], ["进步", "报错", "自答", "像人话", "函数"]],
    "F_M8_05": [["导师", "署名", "作者"], ["挂", "空着"]],
    "F_M8_06": [["大模型", "生成", "AI"], ["引言", "上交", "交差"], ["复现", "对不上"]],
    "F_M9_01": [["顾小满", "小满"], ["庆祝", "蛋糕", "结果"]],
    "F_M9_02": [["陈嘉树"], ["苏晚"], ["聚", "见到", "家常菜"]],
    "F_M9_03": [["这一年", "疲惫", "总结"]],
    "F_M9_04": [["订婚"], ["没定", "没想要定", "还没"]],
    "F_M9_05": [["年糕"], ["照片", "胶片"]],
    "F_M10_01": [["提交", "重投"], ["确认邮件", "十分钟"]],
    "F_M10_02": [["吐"], ["请假"], ["兽医", "处方", "医院", "看"]],
    "F_M10_03": [["年终", "总结", "交表", "提交", "报表"]],
    "F_M10_04": [["订婚"], ["太早", "不急"]],
    "F_M10_05": [["留", "学术"], ["拍板", "没定", "倾向", "锁死"]],
    "F_M11_01": [["苏州"], ["结婚", "婚"]],
    "F_M11_02": [["视频", "拜年"]],
    "F_M11_03": [["妈妈"], ["好转", "利落", "好多"]],
    "F_M11_04": [["孩子", "生育", "养"]],
    "F_M11_05": [["愿望"], ["科研", "健康", "熬"]],
    "F_M12_01": [["先留", "先把", "先在"], ["博士后"], ["这一段", "这段", "一辈子"]],
    "F_M12_02": [["订婚"], ["明年", "不着急", "不急"]],
    "F_M12_03": [["长进", "这一年"]],
    "F_M12_04": [["走通", "说明", "复现"], ["目标"]],
}


def month_groups_from_answer(answer: str) -> list[list[str]]:
    """Month alias groups mentioned in a temporal answer, longest first."""
    text = answer or ""
    groups = [
        ["十一月", "11月", "十一月份"],
        ["十二月", "12月", "十二月份"],
        ["十月", "10月", "十月份"],
        ["一月", "1月", "一月份"],
        ["二月", "2月", "二月份"],
        ["三月", "3月", "三月份"],
        ["四月", "4月", "四月份"],
        ["五月", "5月", "五月份"],
        ["六月", "6月", "六月份"],
        ["七月", "7月", "七月份"],
        ["八月", "8月", "八月份"],
        ["九月", "9月", "九月份"],
    ]
    found: list[list[str]] = []
    remaining = text
    for g in groups:
        if any(alias in remaining for alias in g):
            found.append(list(g))
            for alias in sorted(g, key=len, reverse=True):
                remaining = remaining.replace(alias, " ")
    return found


def turn_month(turn_id: str | None) -> str | None:
    """从 turn_id 解析月份（YYYYMM）。格式 Test/TestYYYYMMDD-HHMM-SEQ-RSRV。"""
    m = re.search(r"(\d{4})(\d{2})(\d{2})", turn_id or "")
    if not m:
        return None
    return m.group(1) + m.group(2)


def turn_day(turn_id: str | None) -> str | None:
    """从 turn_id 解析日期（YYYYMMDD，即「当天」）。格式 Test/TestYYYYMMDD-HHMM-SEQ-RSRV。"""
    m = re.search(r"(\d{4})(\d{2})(\d{2})", turn_id or "")
    if not m:
        return None
    return m.group(1) + m.group(2) + m.group(3)


def temporal_time_score(
    gold_turn_ids: list[str] | None,
    recalled_turn_ids: list[str] | None,
) -> float:
    """时序题时间维度：命中金标轮次「当天」满分，「当月」半价。

    逐 gold turn 独立计分（取平均）：
    - 天级（YYYYMMDD）：recalled 里出现与 gold turn 同一天的 turn → 1.0
    - 月级（YYYYMM）：仅同月不同天 → 0.5（时间方向对但不够精确）
    - 都无 → 0.0
    语料用相对时间表述、原文不含月份词，故时间信息只存在 turn_id 时间戳上。
    """
    rec_days = {turn_day(t) for t in (recalled_turn_ids or []) if turn_day(t)}
    rec_months = {turn_month(t) for t in (recalled_turn_ids or []) if turn_month(t)}
    scores: list[float] = []
    for t in (gold_turn_ids or []):
        d = turn_day(t)
        m = turn_month(t)
        if d and d in rec_days:
            scores.append(1.0)
        elif m and m in rec_months:
            scores.append(0.5)
        else:
            scores.append(0.0)
    return sum(scores) / len(scores) if scores else 0.0


def compact(s: str) -> str:
    return "".join((s or "").split())


def group_hit(group: list[str], text: str) -> bool:
    blob = text or ""
    cblob = compact(blob)
    for alias in group:
        if alias in blob or compact(alias) in cblob:
            return True
    return False


def keyword_score(
    groups: list[list[str]],
    text: str,
    *,
    all_required: bool = False,
) -> tuple[float, list[bool]]:
    if not groups:
        return 0.0, []
    flags = [group_hit(g, text) for g in groups]
    if all_required:
        return (1.0 if all(flags) else 0.0), flags
    return sum(flags) / len(flags), flags


def sentence_score(sentences: list[str], text: str) -> tuple[float, list[bool]]:
    if not sentences:
        return 0.0, []
    cblob = compact(text or "")
    flags = []
    for sent in sentences:
        cs = compact(sent)
        flags.append(bool(cs) and cs in cblob)
    return sum(flags) / len(flags), flags


def turn_score(
    gold_quotes: list[str],
    text: str,
    *,
    gold_turn_ids: list[str] | None = None,
    recalled_turn_ids: list[str] | None = None,
) -> tuple[float, list[bool]]:
    """Recovered gold turns. Prefer turn_id overlap; else quote-in-window."""
    if gold_turn_ids and recalled_turn_ids is not None:
        rec = set(recalled_turn_ids)
        flags = [tid in rec for tid in gold_turn_ids]
        return (sum(flags) / len(flags), flags) if flags else (0.0, [])
    if not gold_quotes:
        return 0.0, []
    cblob = compact(text or "")
    flags = []
    for quote in gold_quotes:
        cq = compact(quote)
        flags.append(bool(cq) and cq in cblob)
    return sum(flags) / len(flags), flags


def score_window(
    text: str,
    *,
    keywords: list[list[str]],
    sentences: list[str],
    gold_quotes: list[str] | None = None,
    gold_turn_ids: list[str] | None = None,
    recalled_turn_ids: list[str] | None = None,
    category: str | None = None,
    optional_keywords: list[list[str]] | None = None,
) -> dict[str, Any]:
    assoc = (category or "") == "association"
    temporal = (category or "") == "temporal"
    kw, kw_flags = keyword_score(keywords, text, all_required=assoc)
    sent, sent_flags = sentence_score(sentences, text)
    quotes = gold_quotes if gold_quotes is not None else sentences
    turn, turn_flags = turn_score(
        quotes,
        text,
        gold_turn_ids=gold_turn_ids,
        recalled_turn_ids=recalled_turn_ids,
    )
    opt = optional_keywords or []
    opt_flags = [group_hit(g, text) for g in opt] if opt else []
    time_score = None
    if assoc:
        combined = kw
    elif temporal:
        # 时序题：时间维度基于 turn_id 的月份（gold turn 的时间戳），而非原文月份词。
        # 语料用相对时间表述，原文不含「三月/六月」；月份在 turn_id 上。
        if gold_turn_ids and recalled_turn_ids is not None:
            time_score = temporal_time_score(gold_turn_ids, recalled_turn_ids)
        elif keywords:
            time_score = 1.0 if turn >= 0.999 else kw
        else:
            time_score = turn
        combined = 0.5 * turn + 0.5 * time_score
    else:
        combined = 0.5 * turn + 0.5 * kw
    return {
        "turn_score": round(turn, 4),
        "keyword_score": round(kw, 4),
        "sentence_score": round(sent, 4),
        "combined": round(combined, 4),
        "passed": bool(all(kw_flags)) if assoc and kw_flags else None,
        "turn_hits": sum(turn_flags),
        "turn_total": len(turn_flags),
        "keyword_hits": sum(kw_flags),
        "keyword_total": len(keywords),
        "sentence_hits": sum(sent_flags),
        "sentence_total": len(sentences),
        "optional_hits": sum(opt_flags),
        "optional_total": len(opt),
        "optional_flags": opt_flags,
        "turn_flags": turn_flags,
        "keyword_flags": kw_flags,
        "sentence_flags": sent_flags,
        "window_chars": len(text or ""),
        "assoc_all_required": assoc,
        "time_score": None if time_score is None else round(time_score, 4),
    }


def load_corpus() -> dict[tuple, dict]:
    idx = {}
    for m in MONTHS:
        rows = json.load(open(os.path.join(CORPUS, f"{m}_pilot.json"), encoding="utf-8"))
        for r in rows:
            idx[(m, int(r["turn"]), r["role"])] = r
    return idx


def load_facts() -> dict[str, dict]:
    out = {}
    for m in MONTHS:
        d = json.load(open(os.path.join(MARKS, f"{m}.json"), encoding="utf-8"))
        for f in d.get("facts", []):
            f = dict(f)
            f["_month"] = m
            out[f["id"]] = f
    return out


def _split_clauses(text: str) -> list[str]:
    parts = re.split(r"[。！？!?；;\n]+", text or "")
    return [p.strip("，,、 ") for p in parts if len(p.strip()) >= 6]


def pick_sentences(quote: str, groups: list[list[str]], limit: int = 3) -> list[str]:
    """Keep clauses that contain at least one keyword group."""
    chosen = []
    for clause in _split_clauses(quote):
        if any(group_hit(g, clause) for g in groups):
            if 8 <= len(clause) <= 80:
                chosen.append(clause)
            elif len(clause) > 80:
                # trim around the first hitting alias
                for g in groups:
                    for a in g:
                        i = clause.find(a)
                        if i >= 0:
                            lo = max(0, i - 12)
                            hi = min(len(clause), i + len(a) + 28)
                            chosen.append(clause[lo:hi].strip("，, "))
                            break
        if len(chosen) >= limit:
            break
    return chosen


def set_cover_turns(
    month: str,
    turns: list[int],
    groups: list[list[str]],
    corpus: dict,
    prefer: int | None = None,
) -> list[int]:
    """Greedy: pick user turns that cover keyword groups. Prefer current cite."""
    remaining = list(range(len(groups)))
    picked: list[int] = []
    candidates = list(turns)
    if prefer in candidates:
        candidates = [prefer] + [t for t in candidates if t != prefer]
    for t in candidates:
        row = corpus.get((month, int(t), "user"))
        if not row:
            continue
        text = row["text"]
        newly = [i for i in remaining if group_hit(groups[i], text)]
        if not newly and t != prefer:
            continue
        if newly or t == prefer:
            picked.append(int(t))
            remaining = [i for i in remaining if i not in newly]
        if not remaining:
            break
    return picked or ([int(prefer)] if prefer else [])


def build_gold(questions: list[dict]) -> tuple[list[dict], dict]:
    corpus = load_corpus()
    report = {"uncovered": [], "retargeted": [], "ok": 0}

    gold_questions = []
    for q in questions:
        refs = q.get("evidence_refs") or []
        explicit = [list(g) for g in (q.get("keywords") or []) if g]
        groups: list[list[str]] = []
        seen = set()
        new_refs = []
        quotes_for_sent: list[tuple[str, list[list[str]]]] = []

        for ref in refs:
            fid = ref.get("fact_id")
            fg = FACT_KEYWORDS.get(fid or "", [])
            key = (fid, tuple(tuple(g) for g in fg))
            if not explicit and key not in seen:
                seen.add(key)
                groups.extend(fg)
            # Gold turns are exactly the cited ones. Do not expand via marks.
            new_refs.append({
                "fact_id": fid,
                "month": ref["month"],
                "turn": int(ref["turn"]),
                "role": ref.get("role", "user"),
            })
            row = corpus.get((ref["month"], int(ref["turn"]), ref.get("role", "user")))
            if row:
                quotes_for_sent.append((row["text"], fg))

        if (q.get("category") or "") == "temporal":
            groups = month_groups_from_answer(q.get("answer") or "")
        elif explicit:
            groups = explicit

        # dedupe refs
        uniq = []
        seen_ref = set()
        for r in new_refs:
            k = (r.get("fact_id"), r["month"], r["turn"], r.get("role", "user"))
            if k in seen_ref:
                continue
            seen_ref.add(k)
            uniq.append(r)

        blob = "\n".join(t for t, _ in quotes_for_sent)
        if (q.get("category") or "") == "temporal":
            kept_groups = list(groups)
            dropped = []
        else:
            kept_groups = [g for g in groups if group_hit(g, blob)]
            dropped = [g for g in groups if g not in kept_groups]
        groups = kept_groups
        if dropped:
            report["uncovered"].append({
                "qa_id": q["qa_id"],
                "dropped_unused_fact_kw": dropped,
            })
        if groups:
            report["ok"] += 1

        sentences: list[str] = []
        for quote, fg in quotes_for_sent:
            for s in pick_sentences(quote, fg or groups, limit=2):
                if s not in sentences:
                    sentences.append(s)
        sentences = sentences[:8]

        opt_groups = [list(g) for g in (q.get("optional_keywords") or []) if g]
        opt_kept = [g for g in opt_groups if group_hit(g, blob)] if blob else opt_groups

        gold_questions.append({
            **q,
            "evidence_refs": uniq,
            "keywords": groups,
            "optional_keywords": opt_kept,
            "sentences": sentences,
        })

    return gold_questions, report


def recency_window(stream: list[dict], q_offset: int, budget: int) -> str:
    """Last `budget` chars of corpus strictly before question offset."""
    if budget <= 0:
        return ""
    parts = []
    total = 0
    for msg in reversed(stream):
        if msg["offset"] >= q_offset:
            continue
        t = msg["text"]
        parts.append(t)
        total += len(t)
        if total >= budget:
            break
    text = "".join(reversed(parts))
    if len(text) > budget:
        text = text[-budget:]
    return text


def evidence_window(quotes: list[str], budget: int | None = None) -> str:
    text = "\n".join(quotes)
    if budget is not None and len(text) > budget:
        return text[:budget]
    return text
