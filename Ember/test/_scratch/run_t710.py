#!/usr/bin/env python3
"""T710 全量测试：710 轮实时回放 + 四层归因评估 + control 遗忘曲线 + 陷阱判定。

流程：
  Phase 1 回放：逐 user 轮调 /api/conversations/{id}/messages（真实 LLM 实时切片），
            control 计划的 offset 查询在对应轮次穿插执行；每 10 轮 checkpoint 断点续跑
  Phase 2 等待：待切片/标注落盘
  Phase 3 评估：65 test facts + 15 control facts 逐条 query → top-K 记录 + 四层归因
            L1 切片覆盖（注入文本在卡正文中）L2 摘要可检索（title/summary 含关键词）
            L3 检索（query top-K 含相关卡）L4 回答（保留字段，本次为 API 级不填）
  Phase 4 陷阱：5 原陷阱 + 7 不应召回（非空即误召回）+ 10 应召回（关键词覆盖率>=0.5）
输出：test/output/t710/run_<mode>.json（mode=mixed 混合 / text 纯检索）

用法: python test/run_t710.py [--port 1318] [--mode mixed|text] [--resume]
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test"))

PORT = "1318"
BASE = f"http://127.0.0.1:{PORT}"
MODE = "mixed"
BUCKETS = os.path.join(ROOT, "test", "data-t710-buckets")
CORPUS = os.path.join(ROOT, "test", "data-t710", "corpus_710.json")
OUT_DIR = os.path.join(ROOT, "test", "output", "t710")
CHECKPOINT = os.path.join(OUT_DIR, "replay_checkpoint.json")
TOKEN_FILE = os.path.join(ROOT, "test", ".test_token_t710")
PWD = "t710-pass"

args = sys.argv[1:]
EVAL_ONLY = False
for i, a in enumerate(args):
    if a == "--port" and i + 1 < len(args):
        PORT = args[i + 1]
        BASE = f"http://127.0.0.1:{PORT}"
    elif a == "--mode" and i + 1 < len(args):
        MODE = args[i + 1]
    elif a == "--eval-only":
        EVAL_ONLY = True

os.makedirs(OUT_DIR, exist_ok=True)
corpus = json.load(open(CORPUS, encoding="utf-8"))
CONV = corpus["conversation"]
FACTS = corpus["facts"]
CONTROL = corpus["control_facts"]
TRAPS = corpus["trap_queries"]
CTRL_CFG = corpus.get("control_test_config", {})
TRAPS_V2 = json.load(open(os.path.join(ROOT, "test", "semantic_traps.json"), encoding="utf-8"))


def _token() -> str:
    if os.path.exists(TOKEN_FILE):
        return open(TOKEN_FILE, encoding="ascii").read().strip()
    return ""


def auth():
    tok = _token()
    if tok:
        try:
            r = _req("/api/health", tok=tok)
            if r.get("success"):
                return
        except Exception:
            pass
    # setup 或 login
    for path in ("/api/auth/setup", "/api/auth/login"):
        try:
            req = urllib.request.Request(
                BASE + path, data=json.dumps({"password": PWD}).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=15) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
            if d.get("success") and d.get("data", {}).get("token"):
                open(TOKEN_FILE, "w", encoding="ascii").write(d["data"]["token"])
                return
        except Exception:
            continue
    raise RuntimeError("auth failed")


def _req(path, payload=None, method=None, tok=None, raw=False):
    url = BASE + path
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url, data=data,
        headers={"Authorization": "Bearer " + (tok or _token()), "Content-Type": "application/json"},
        method=method or ("POST" if data else "GET"),
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        if raw:
            return r
        return json.loads(r.read().decode("utf-8", "replace"))


def send_turn(conv_id, text):
    url = f"{BASE}/api/conversations/{conv_id}/messages"
    payload = {"content": text, "depth": "standard", "max_output_tokens": 400, "show_thinking": False}
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                 headers={"Authorization": "Bearer " + _token(), "Content-Type": "application/json"})
    t0 = time.time()
    done = None
    with urllib.request.urlopen(req, timeout=300) as resp:
        buf = b""
        for chunk in resp:
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                s = line.decode("utf-8", "replace").strip()
                if s.startswith("data:"):
                    p = s[5:].strip()
                    if not p or p == "[DONE]":
                        continue
                    try:
                        ev = json.loads(p)
                    except json.JSONDecodeError:
                        continue
                    if ev.get("type") == "done":
                        done = ev
                    elif ev.get("type") == "error":
                        raise RuntimeError("SSE error: " + str(ev.get("error")))
    return done or {}, round(time.time() - t0, 2)


def cards_search(q, top_k=8):
    import urllib.parse
    d = _req("/api/cards/search?q=" + urllib.parse.quote(q) + f"&limit={top_k}")
    results = list((d.get("data") or {}).get("results") or [])
    return results[:top_k]


def breath(q, top_k=8):
    d = _req("/api/breath", {"query": q, "top_k": top_k})
    return list((d.get("data") or {}).get("hits") or [])


def all_cards():
    """读本地卡 store（test/data-t710-buckets/cards）全部卡。"""
    base = os.path.join(BUCKETS, "cards")
    out = []
    if os.path.isdir(base):
        for fn in os.listdir(base):
            if not fn.endswith(".json"):
                continue
            try:
                out.append(json.load(open(os.path.join(base, fn), encoding="utf-8")))
            except Exception:
                continue
    return out


def _norm_text(t: str) -> str:
    t = re.sub(r"(?<=\d)\s+", "", t or "")
    t = re.sub(r"\s+(?=\d)", "", t)
    return t.lower()


def keyword_groups(fact: dict) -> list:
    groups = []
    for item in fact.get("expected_keywords") or []:
        if isinstance(item, (list, tuple)):
            groups.append([_norm_text(str(x)) for x in item if str(x).strip()])
        else:
            groups.append(_norm_text(str(item)))
    return groups


def group_hit(groups: list, text: str) -> int:
    t = _norm_text(text)
    hit = 0
    for g in groups:
        if isinstance(g, list):
            if any(x in t for x in g):
                hit += 1
        else:
            if g in t:
                hit += 1
    return hit


def flatten_keywords(fact: dict) -> list:
    out = []
    for item in fact.get("expected_keywords") or []:
        if isinstance(item, (list, tuple)):
            out.extend(_norm_text(str(x)) for x in item if str(x).strip())
        else:
            out.append(_norm_text(str(item)))
    return out


def fact_layers(fact, cards):
    """四层归因：L1 切片覆盖 / L2 摘要可检索 / L3 检索命中（在 run_eval 里填）

    L1 卡定位：先精确命中（任一注入轮原文在正文），找不到再弱匹配兜底
    （半数关键词组在正文）。避免弱匹配抢在精确命中之前选错卡。
    """
    groups = keyword_groups(fact)
    inj_turns = fact.get("injected_at_turns") or []
    if isinstance(inj_turns, (int, float)):
        inj_turns = [int(inj_turns)]
    # 注入轮文本（语料 user 文本）
    texts = []
    for tn in inj_turns:
        for row in CONV:
            if row["turn"] == int(tn) and row.get("role") == "user":
                texts.append(str(row.get("text") or ""))
    l1_card = None
    l2 = False
    l2_card = None

    def mark(c):
        nonlocal l2, l2_card
        st = (str(c.get("title") or "") + " " + str(c.get("summary") or "")).lower()
        l2 = group_hit(groups, st) > 0
        l2_card = c.get("id")

    # 第一遍：exact 命中（任一注入轮原文在正文）
    for c in cards:
        blob = (str(c.get("content") or "") + " " + str(c.get("excerpt") or "")).lower()
        if any(st and st.lower() in blob for st in texts):
            l1_card = c.get("id")
            mark(c)
            break

    # 第二遍：弱匹配兜底（半数关键词组在正文）
    if not l1_card:
        for c in cards:
            blob = (str(c.get("content") or "") + " " + str(c.get("excerpt") or "")).lower()
            hit = group_hit(groups, blob)
            if groups and hit >= max(1, len(groups) // 2):
                l1_card = c.get("id")
                mark(c)
                break

    return {"l1_coverage": bool(l1_card), "l1_card": l1_card, "l2_summary": bool(l2), "l2_card": l2_card, "keywords": groups}


def main():
    auth()
    # control 计划（injected_max + offset 查询）
    ctrl_plan = []
    offsets = CTRL_CFG.get("default_offsets", [200])
    for cf in CONTROL:
        fid = cf["fact_id"]
        inj = cf.get("injected_at_turns") or [0]
        if isinstance(inj, (int, float)):
            inj = [int(inj)]
        for off in offsets:
            t = max(inj) + off
            ctrl_plan.append({"fid": fid, "test_at_turn": t, "offset": off})
    ctrl_by_turn = {}
    for p in ctrl_plan:
        ctrl_by_turn.setdefault(p["test_at_turn"], []).append(p)

    conv_id = None
    # Phase 1 回放（--eval-only 跳过）
    checkpoint = {}
    if os.path.exists(CHECKPOINT):
        checkpoint = json.load(open(CHECKPOINT, encoding="utf-8"))
    start_turn = int(checkpoint.get("next_turn") or 1)
    conv_id = checkpoint.get("conv_id")
    replay_log = list(checkpoint.get("replay_log") or [])

    if not EVAL_ONLY:
        if not conv_id:
            d = _req("/api/conversations", {"title": f"T710 回放 {MODE}", "mode": "chat"})
            conv_id = d["data"]["id"]
            checkpoint["conv_id"] = conv_id

        print(f"[t710] 回放从 turn {start_turn} 开始，conv={conv_id}", flush=True)
        t_last = time.time()
        for row in CONV:
            tn = int(row.get("turn") or 0)
            if tn < start_turn:
                continue
            # control 穿插查询
            for p in ctrl_by_turn.get(tn, []):
                try:
                    hits = cards_search(cf_query(p["fid"]), top_k=8)
                    replay_log.append({"type": "control_query", "turn": tn, "fid": p["fid"], "offset": p["offset"],
                                       "top": [{"id": h.get("id"), "score": h.get("score"), "source": h.get("source")} for h in hits[:5]]})
                except Exception as e:
                    replay_log.append({"type": "control_query", "turn": tn, "fid": p["fid"], "offset": p["offset"], "error": str(e)[:120]})
            if row.get("role") != "user":
                continue
            text = str(row.get("text") or "").strip()
            if not text:
                continue
            for attempt in range(3):
                try:
                    done, elapsed = send_turn(conv_id, text)
                    replay_log.append({"type": "turn", "turn": tn, "elapsed_s": elapsed,
                                       "usage": (done or {}).get("usage")})
                    break
                except Exception as e:
                    if attempt == 2:
                        replay_log.append({"type": "turn", "turn": tn, "error": str(e)[:150]})
                        print(f"[t710] turn {tn} 失败: {e}", flush=True)
                    else:
                        time.sleep(3)
            time.sleep(0.6)
            if tn % 10 == 0:
                checkpoint["next_turn"] = tn + 1
                checkpoint["replay_log"] = replay_log
                json.dump(checkpoint, open(CHECKPOINT, "w", encoding="utf-8"), ensure_ascii=False)
                rate = 10 / max(time.time() - t_last, 1)
                t_last = time.time()
                print(f"[t710] turn {tn}/710 （约 {rate*60:.0f} 轮/分钟）", flush=True)
    else:
        print(f"[t710] --eval-only：跳过回放，直接评估现有 store（conv={conv_id or '无'}）", flush=True)

    # Phase 2 等标注落盘（120s 上限，轮询 pending 数）
    print("[t710] 等待切片/标注落盘...", flush=True)
    for _ in range(24):
        time.sleep(5)
        cards = all_cards()
        pend = [c for c in cards if str(c.get("annotate_status") or "") in ("pending", "annotating")]
        if not pend:
            break
    cards = all_cards()
    print(f"[t710] 卡总数 {len(cards)}，未完成标注 {len(pend)}", flush=True)

    # Phase 3 事实评估（2026-08-15 用户裁定：召回只看 top-3，其余不算通过）
    fact_records = []
    for fact in FACTS + CONTROL:
        q = fact["query_template"]
        groups = keyword_groups(fact)
        try:
            top = cards_search(q, top_k=3)
        except Exception as e:
            top = []
            print(f"[t710] fact {fact['fact_id']} 查询失败: {e}", flush=True)
        top_ids = [h.get("id") for h in top]
        layers = fact_layers(fact, cards)
        hit_kw = 0
        blob_all = " ".join(
            str(h.get("title") or "") + " " + str(h.get("summary") or "") for h in top
        ).lower()
        if groups:
            hit_kw = group_hit(groups, blob_all) / len(groups)
        l3 = any(c.get("id") == layers.get("l1_card") for c in top if c.get("id")) if layers.get("l1_card") else False
        fact_records.append({
            "fact_id": fact["fact_id"], "group": fact.get("group", "test"),
            "injected_at_turns": fact.get("injected_at_turns"),
            "expected_keywords": fact.get("expected_keywords"),
            "kw_coverage": round(hit_kw, 3), "passed": hit_kw >= 0.5,
            "l1_coverage": layers["l1_coverage"], "l1_card": layers["l1_card"],
            "l2_summary": layers["l2_summary"], "l3_top3_hit": bool(l3),
            "top": [{"id": h.get("id"), "score": h.get("score"), "source": h.get("source"),
                     "title": h.get("title")} for h in top[:3]],
        })
        if fact["fact_id"] in ("F001", "F004", "F065", "C001"):
            print(f"[t710] fact {fact['fact_id']}: kw={hit_kw:.2f} L1={layers['l1_coverage']} L2={layers['l2_summary']} L3={l3}", flush=True)

    # Phase 4 陷阱
    trap_records = []
    for trap in TRAPS:
        q = trap.get("query") or trap.get("query_template")
        try:
            hits = cards_search(q, top_k=5)
            blob = " ".join(str(h.get("title") or "") + " " + str(h.get("summary") or "") for h in hits).lower()
            leaked = [k for k in (trap.get("leak_entities") or []) if str(k).lower() in blob]
            trap_records.append({"trap_id": trap.get("trap_id"), "query": q, "returned": len(hits),
                                 "leaked": leaked, "hallucinated": bool(leaked)})
        except Exception as e:
            trap_records.append({"trap_id": trap.get("trap_id"), "query": q, "error": str(e)[:100]})
    for t2 in TRAPS_V2.get("no_recall_traps", []) + TRAPS_V2.get("recall_traps", []):
        q = t2["query"]
        expect = t2["expect"]
        try:
            hits = cards_search(q, top_k=5)
            blob = " ".join(str(h.get("title") or "") + " " + str(h.get("summary") or "") for h in hits).lower()
            if expect == "none":
                # 判定 v2（2026-08-15 用户裁定）：不召回陷阱 = top-K 无泄漏实体词
                # （cards/search 恒返回 top-20，「len(hits)==0」判定无效）
                leaked = [k for k in (t2.get("leak_entities") or []) if str(k).lower() in blob]
                ok = (len(leaked) == 0)
                trap_records.append({"trap_id": t2["trap_id"], "query": q, "returned": len(hits),
                                     "leaked": leaked, "no_recall_ok": ok})
            else:
                kws = [str(k).lower() for k in (t2.get("note") or "").split("（")[0:1]]
                blob = " ".join(str(h.get("title") or "") + " " + str(h.get("summary") or "") for h in hits).lower()
                # 用 target_facts 的 expected_keywords 判定
                tf = t2.get("target_facts") or []
                allkw = []
                for fid in tf:
                    for f in FACTS:
                        if f["fact_id"] == fid:
                            allkw += flatten_keywords(f)
                hit = sum(1 for k in allkw if k in blob) / len(allkw) if allkw else 0
                trap_records.append({"trap_id": t2["trap_id"], "query": q, "returned": len(hits),
                                     "kw_coverage": round(hit, 3), "recall_ok": hit >= 0.5})
        except Exception as e:
            trap_records.append({"trap_id": t2["trap_id"], "query": q, "error": str(e)[:100]})

    summary = {
        "mode": MODE, "conv_id": conv_id,
        "replay": {"turns": len([r for r in replay_log if r.get("type") == "turn"]),
                   "errors": [r for r in replay_log if r.get("error")]},
        "cards_total": len(cards),
        "fact_results": fact_records,
        "trap_results": trap_records,
        "aggregates": {
            "test_passed": sum(1 for r in fact_records if r.get("group") == "test" and r["passed"]),
            "test_total": sum(1 for r in fact_records if r.get("group") == "test"),
            "test_recall_at3": sum(1 for r in fact_records if r.get("group") == "test" and r["l3_top3_hit"]),
            "ctrl_recall_at3": sum(1 for r in fact_records if r.get("group") != "test" and r["l3_top3_hit"]),
            "l1_coverage": round(sum(1 for r in fact_records if r["l1_coverage"]) / max(len(fact_records), 1), 3),
            "l2_summary": round(sum(1 for r in fact_records if r["l2_summary"]) / max(len(fact_records), 1), 3),
            "trap_hallucinated": sum(1 for r in trap_records if r.get("hallucinated")),
            "no_recall_ok": sum(1 for r in trap_records if r.get("no_recall_ok")),
            "no_recall_total": sum(1 for r in trap_records if "no_recall_ok" in r),
            "recall_ok": sum(1 for r in trap_records if r.get("recall_ok")),
            "recall_total": sum(1 for r in trap_records if "recall_ok" in r),
        },
    }
    out = os.path.join(OUT_DIR, f"run_{MODE}.json")
    json.dump(summary, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[t710] DONE -> {out}", flush=True)
    return 0


def cf_query(fid):
    for f in CONTROL:
        if f["fact_id"] == fid:
            return f["query_template"]
    return fid


if __name__ == "__main__":
    raise SystemExit(main())
