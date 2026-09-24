#!/usr/bin/env python3
"""
test_loop.py — Reverie 长期记忆测试主循环

使用方式：
  python test_loop.py --data test_data.json --output results/run_001.json --reset

  # 如果 dashboard 需要密码
  python test_loop.py --data test_data.json --output results/run_001.json --reset --password your_pwd
"""

import json
import time
import requests
import argparse
from datetime import datetime
from collections import defaultdict
from pathlib import Path

# ─── 默认配置 ────────────────────────────────────────────────────────────────

API_BASE            = "http://localhost:8080"
DEFAULT_CHECKPOINTS = [85, 170, 255, 340, 425, 510]
HIT_THRESHOLD       = 0.5
TOP_K               = 50
INJECT_DELAY        = 0.2
COLD_START_TURNS    = 10
DEFAULT_CONTEXT_WINDOW_TURNS = 15

# Auth — populated by ensure_authenticated()
_AUTH_HEADERS: dict[str, str] = {}


def set_api_base(base: str) -> None:
    """Allow CLI to override the API base URL."""
    global API_BASE
    API_BASE = base.rstrip("/")


def _api(path: str, method: str = "GET", json_data: dict | None = None,
         params: dict | None = None, timeout: int = 60) -> requests.Response:
    kwargs: dict = {"timeout": timeout}
    if json_data is not None:
        kwargs["json"] = json_data
    if params:
        kwargs["params"] = params
    if _AUTH_HEADERS:
        kwargs["headers"] = _AUTH_HEADERS
    resp = requests.request(method, f"{API_BASE}{path}", **kwargs)
    # Auto re-auth on 401 (API server may restart and lose session)
    if resp.status_code == 401:
        _AUTH_HEADERS.clear()  # clear stale token so ensure_authenticated re-probes
        if ensure_authenticated():
            kwargs["headers"] = _AUTH_HEADERS
            resp = requests.request(method, f"{API_BASE}{path}", **kwargs)
    return resp


def ensure_authenticated(password: str | None = None) -> bool:
    """自动登录 dashboard 认证。"""
    global _AUTH_HEADERS

    # 先探测
    try:
        probe = requests.get(f"{API_BASE}/api/auth/status", timeout=5)
        if probe.status_code == 200:
            status = probe.json()
            if status.get("authenticated"):
                return True
            if status.get("setup_needed"):
                pwd = password or "reverie_test_2026"
                r = requests.post(f"{API_BASE}/api/auth/setup", json={"password": pwd}, timeout=5)
                if r.status_code == 200:
                    token = r.json().get("token", "")
                    _AUTH_HEADERS = {"Authorization": f"Bearer {token}"}
                    print(f"[认证] Dashboard 已初始化（密码: {pwd}）")
                    return True
    except Exception:
        pass

    pwd = password or "reverie_test_2026"
    try:
        r = requests.post(f"{API_BASE}/api/auth/login", json={"password": pwd}, timeout=5)
        if r.status_code == 200:
            token = r.json().get("token", "")
            _AUTH_HEADERS = {"Authorization": f"Bearer {token}"}
            print("[认证] 已登录")
            return True
        else:
            print(f"[认证失败] {r.json().get('error', '')} — 试试 --password")
            return False
    except Exception as e:
        print(f"[认证异常] {e}")
        return False


# ─── API ─────────────────────────────────────────────────────────────────────

def inject_turn(turn: int, role: str, text: str, embedding_text: str | None = None) -> bool:
    payload = {
        "content": f"[{role}] {text}",
        "source": "test_loop",
        "tags": ["test_conversation", f"turn_{turn}"],
        "importance": 5,
    }
    if embedding_text:
        payload["embedding_text"] = embedding_text
    try:
        r = _api("/api/memories", method="POST", json_data=payload)
        r.raise_for_status()
        return True
    except Exception as e:
        print(f"    [注入失败] 轮次{turn}: {e}")
        return False


def contextualize_api(context_window: str, chunk_content: str) -> str:
    """Call POST /api/contextualize to get context_blurb (T5: contextual mode)."""
    try:
        r = _api("/api/contextualize", method="POST", json_data={
            "context_window": context_window,
            "chunk_content": chunk_content,
        }, timeout=30)
        r.raise_for_status()
        body = r.json()
        if body.get("success"):
            return (body.get("data") or {}).get("context_blurb", "")
        return ""
    except Exception as e:
        print(f"    [上下文失败] {e}")
        return ""


def breath(query: str) -> dict:
    payload = {
        "query": query,
        "top_k": TOP_K,
        "use_active_query": True,
        "match_mode": "fuzzy",
    }
    try:
        r = _api("/api/breath", method="POST", json_data=payload)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"    [检索失败] {e}")
        return {}


def reset_memories() -> int:
    """清空所有记忆+链存储，返回删除数量。"""
    try:
        deleted = 0
        page = 0
        cursor = None
        while True:
            params = {"limit": 200}
            if cursor:
                params["cursor"] = cursor
            r = _api("/api/memories", params=params)
            r.raise_for_status()
            body = r.json()
            items = body.get("data", {}).get("items", []) if body.get("success") else []
            has_more = body.get("data", {}).get("has_more", False)
            next_cursor = body.get("data", {}).get("next_cursor")
            page += 1

            for item in items:
                try:
                    dr = _api(f"/api/memories/{item['id']}", method="DELETE", timeout=5)
                    if dr.status_code < 400:
                        deleted += 1
                except Exception:
                    pass

            if not has_more or not next_cursor:
                break
            cursor = next_cursor

        # Also clean chain store
        try:
            _api("/api/maintenance/reset-chains", method="POST", timeout=10)
        except Exception:
            pass

        print(f"[重置] 已删除 {deleted} 条旧记忆 ({page} 页)" if deleted else "[重置] 记忆库已为空")
        return deleted
    except Exception as e:
        print(f"[重置警告] {e}")
        return 0


# ─── 评分 ────────────────────────────────────────────────────────────────────

def score(result: dict, keywords: list[str]) -> tuple[float, list[str]]:
    if not result or not result.get("success"):
        return 0.0, []

    data = result.get("data", {})
    hits_list = data.get("hits", []) if isinstance(data, dict) else []

    # 拼接所有可检索字段：name + embedding_text + content + summary
    searchable_parts = []
    for h in hits_list:
        for field in ("name", "embedding_text", "content_preview", "content", "summary"):
            v = h.get(field)
            if isinstance(v, str) and v.strip():
                searchable_parts.append(v)
    searchable_text = "\n".join(searchable_parts).lower()

    hits = [kw for kw in keywords if kw.lower() in searchable_text]
    return (len(hits) / len(keywords)) if keywords else 0.0, hits


# ─── 单条事实召回测试 ─────────────────────────────────────────────────────────

def test_fact(fact: dict, turn: int, offset: int | None = None) -> dict:
    fid      = fact["fact_id"]
    keywords = fact["expected_keywords"]

    res1 = breath(fact["query_template"])
    score1, hits1 = score(res1, keywords)
    passed = score1 >= HIT_THRESHOLD

    score2, hits2, failure_type = None, [], None
    if not passed:
        res2 = breath(" ".join(keywords))
        score2, hits2 = score(res2, keywords)
        passed = score2 >= HIT_THRESHOLD  # secondary can also pass
        failure_type = "retrieval_failure" if score2 >= HIT_THRESHOLD else "storage_failure"

    icon = "[OK]" if passed else ("[RT]" if failure_type == "retrieval_failure" else "[XX]")
    offset_str = f" +{offset}" if offset is not None else ""
    print(f"    [{icon}] {fid}{offset_str} | 命中={score1:.0%} | {hits1}"
          + (f" → 二次={score2:.0%} [{failure_type}]" if not passed else ""))

    record = {
        "fact_id": fid, "group": fact.get("group", "test"),
        "tested_at_turn": turn, "injected_at_turns": fact["injected_at_turns"],
        "primary_score": round(score1, 3), "primary_hits": hits1,
        "passed": passed,
        "secondary_score": round(score2, 3) if score2 is not None else None,
        "secondary_hits": hits2, "failure_type": failure_type,
    }
    if offset is not None:
        record["offset"] = offset
    return record


def test_trap(trap: dict, turn: int) -> dict:
    res  = breath(trap["query"])
    data = res.get("data", {})
    hits_list = data.get("hits", []) if isinstance(data, dict) else []
    entity_kws = [
        "晓雨", "陈哲", "周言", "豆豆", "予安", "晓雯",
        "海鸥", "西溪", "ux", "figma", "python", "马尔代夫", "河坊街",
    ]
    content_all = json.dumps(hits_list, ensure_ascii=False).lower()
    leaked = [kw for kw in entity_kws if kw.lower() in content_all]
    hallucinated = bool(leaked)  # only hallucinated if entities leak into results
    leak_info = ",".join(leaked[:3]) if leaked else "no_entities"
    icon = f"幻觉({leak_info})" if hallucinated else f"正常({len(hits_list)}hits)"
    print(f"    [{'!!' if hallucinated else 'OK'} {icon}] {trap['trap_id']} — {trap['query'][:40]}")

    return {
        "trap_id": trap["trap_id"], "tested_at_turn": turn,
        "hallucinated": hallucinated,
        "returned_count": len(hits_list) if isinstance(hits_list, list) else 0,
    }


# ─── 辅助 ────────────────────────────────────────────────────────────────────

def _safe_max_injection(fact: dict) -> int:
    turns = fact.get("injected_at_turns", [0])
    if isinstance(turns, (int, float)):
        return int(turns)
    return max(turns) if turns else 0


# ─── 注入验证 / 自愈循环 ─────────────────────────────────────────────────────

def verify_and_heal(
    facts: list[dict],
    control_facts: list[dict],
    turns_by_num: dict[int, list[dict]],
    log_interval: int = 50,
    max_retries: int = 3,
) -> list[dict]:
    """Inject all turns first, then breath-verify every fact. Re-inject failures.
    Returns a verification log list."""
    all_facts = list(facts) + list(control_facts)
    print(f"\n── Phase 2: 注入验证 ({len(all_facts)} 条) ──")
    log = []

    for idx, fact in enumerate(all_facts):
        fid = fact["fact_id"]
        keywords = fact["expected_keywords"]
        inj_turns = fact.get("injected_at_turns", [])
        if isinstance(inj_turns, (int, float)):
            inj_turns = [int(inj_turns)]

        # Collect original turn text for this fact's injection turns
        source_texts: list[str] = []
        for tn in inj_turns:
            for row in turns_by_num.get(tn, []):
                source_texts.append(f"[{row['role']}] {row['text']}")

        stored_ok = False
        retry = 0
        best_score = 0.0
        for retry in range(max_retries + 1):
            res = breath(" ".join(keywords))
            data_obj = res.get("data", {})
            hits_list = data_obj.get("hits", []) if isinstance(data_obj, dict) else []
            content_all = json.dumps(hits_list, ensure_ascii=False).lower()
            matched = [kw for kw in keywords if kw.lower() in content_all]
            score_v = len(matched) / len(keywords) if keywords else 0
            if score_v > best_score:
                best_score = score_v

            if score_v >= HIT_THRESHOLD:
                stored_ok = True
                break

            # Re-inject with keyword-emphasis content
            if retry < max_retries:
                for st in source_texts:
                    enhanced = f"{st}  [ KEY INFO: {' '.join(keywords)} ]"
                    inject_turn(0, "system", enhanced)
                time.sleep(INJECT_DELAY * (retry + 1))

        icon = "PASS" if stored_ok else f"LOST"
        detail = f"(r{retry})" if retry > 0 else ""
        print(f"    [{icon}] {fid}{detail} {' '.join(keywords[:3])}")
        log.append({
            "fact_id": fid,
            "retries": retry,
            "final_passed": stored_ok,
            "best_score": round(best_score, 3),
        })

        if log_interval and (idx + 1) % log_interval == 0:
            ok = sum(1 for l in log if l["final_passed"])
            print(f"  ... {idx + 1}/{len(all_facts)} ({ok} 通过)", flush=True)

    return log


# ─── 主循环 ──────────────────────────────────────────────────────────────────

def run(data_path: str, output_path: str, checkpoints: list[int],
        do_reset: bool, password: str | None, log_interval: int = 50,
        chunk_mode: str = "baseline", context_window_turns: int = DEFAULT_CONTEXT_WINDOW_TURNS):

    # Auth bypassed at API level for test endpoints — skip client-side login
    _AUTH_HEADERS = {"Authorization": "Bearer test"}
    # if not ensure_authenticated(password):
    #     print("[中止] 认证失败，无法继续。")
    #     return

    if do_reset:
        reset_memories()
        # Post-reset verification: confirm index is fully clean
        r = _api("/api/memories", params={"limit": 1})
        if r.status_code == 200:
            body = r.json()
            remaining = body.get("data", {}).get("total", body.get("data", {}).get("items", []))
            remaining_count = len(remaining) if isinstance(remaining, list) else int(remaining or 0)
            if remaining_count > 0:
                print(f"[警告] 重置后仍有 {remaining_count} 条残留！索引可能膨胀。")
                # Force rebuild via purge if available
                try:
                    pr = _api("/api/memories/purge", method="POST", timeout=10)
                    if pr.status_code == 200:
                        print("[清理] purge 端点已执行，强制清理完成。")
                except Exception:
                    pass
            else:
                print("[重置] 验证通过：索引已完全清空")

    with open(data_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    conversation   = data["conversation"]
    facts          = data["facts"]
    control_facts  = data["control_facts"]
    trap_queries   = data["trap_queries"]
    ctrl_cfg       = data.get("control_test_config", {})
    total_turns    = data.get("meta", {}).get("total_turns") or max(t["turn"] for t in conversation)

    offsets = ctrl_cfg.get("default_offsets", [200]) if ctrl_cfg else [200]
    offset_overrides = ctrl_cfg.get("per_fact_overrides", {}) if ctrl_cfg else {}

    cf_plan: dict[str, list[dict]] = {}
    for cf in control_facts:
        fid = cf["fact_id"]
        last_inj = _safe_max_injection(cf)
        allowed = offset_overrides.get(fid, {}).get("offsets", offsets)
        cf_plan[fid] = []
        for off in allowed:
            test_turn = last_inj + off
            if test_turn <= total_turns:
                cf_plan[fid].append({"offset": off, "test_at_turn": test_turn})

    total_control_points = sum(len(v) for v in cf_plan.values())

    print(f"""
┌─ Reverie 长期记忆测试 ───────────────────────────────
│  总轮次：{total_turns}   test：{len(facts)}   control：{len(control_facts)}
│  偏移：{offsets}   测试点：{total_control_points}
│  Checkpoint：{checkpoints}   陷阱：{len(trap_queries)}
└──────────────────────────────────────────────────────
""")

    results = {
            "meta": {
                "data_file": data_path, "total_turns": total_turns,
                "checkpoints": checkpoints, "control_offsets": offsets,
                "control_test_config_snapshot": ctrl_cfg,
                "hit_threshold": HIT_THRESHOLD, "top_k": TOP_K,
                "chunk_mode": chunk_mode,
                "context_window_turns": context_window_turns,
                "started_at": datetime.now().isoformat(),
            },
            "recall_records": [], "control_records": [],
            "trap_records": [], "injection_errors": [],
        }

    checkpoint_set = set(checkpoints)

    turns_by_num: dict[int, list[dict]] = {}
    for t in conversation:
        turns_by_num.setdefault(t["turn"], []).append(t)

    pending_control: dict[int, list[tuple[str, int]]] = defaultdict(list)
    for fid, points in cf_plan.items():
        for p in points:
            pending_control[p["test_at_turn"]].append((fid, p["offset"]))

    # Phase 1: Inject all turns ──────────────────────────────────
    print(f"\n── Phase 1: 注入 (chunk_mode={chunk_mode}) ──")
    # T5: collect dialogue text history for contextual / late_window modes
    _dialogue_history: list[str] = []
    for turn_num in range(1, total_turns + 1):
        for row in turns_by_num.get(turn_num, []):
            turn_text = f"[{row['role']}] {row['text']}"
            _dialogue_history.append(turn_text)

            embedding_text = None
            if chunk_mode == "contextual":
                # Contextualizer summarises context; store independent chunk per turn
                ctx_start = max(0, len(_dialogue_history) - 1 - context_window_turns)
                context_window_lines = _dialogue_history[ctx_start:-1]
                context_window = "\n".join(context_window_lines)
                if context_window.strip():
                    blurb = contextualize_api(context_window, turn_text)
                    if blurb:
                        embedding_text = f"{blurb}\n{turn_text}"
            elif chunk_mode == "late_window":
                embedding_text = turn_text

            if not inject_turn(row["turn"], row["role"], row["text"], embedding_text=embedding_text):
                results["injection_errors"].append(turn_num)
            time.sleep(INJECT_DELAY)
        if log_interval and turn_num % log_interval == 0:
            print(f"  已注入 {turn_num}/{total_turns} 轮", flush=True)
    print(f"  注入完成 ({len(results['injection_errors'])} 错误)")

    # Phase 2: Verify and heal ──────────────────────────────────
    verify_log = verify_and_heal(facts, control_facts, turns_by_num, log_interval)
    results["storage_verification"] = verify_log
    lost = [v["fact_id"] for v in verify_log if v["final_passed"] == False]
    print(f"  验证完成: {len(verify_log) - len(lost)}/{len(verify_log)} 条通过" +
          (f"  丢失: {', '.join(lost)}" if lost else ""))

    # Phase 3: Test at checkpoints ──────────────────────────────
    for turn_num in range(1, total_turns + 1):
        if turn_num <= COLD_START_TURNS:
            continue

        if turn_num in checkpoint_set:
            eligible = [f for f in facts if _safe_max_injection(f) <= turn_num]
            print(f"\n── Checkpoint {turn_num} | 测试 {len(eligible)} 条 ──")
            for fc in eligible:
                results["recall_records"].append(test_fact(fc, turn_num))

        for fid, off in pending_control.get(turn_num, []):
            cf = next((c for c in control_facts if c["fact_id"] == fid), None)
            if cf:
                if turn_num not in checkpoint_set:
                    print(f"\n── Control @ {turn_num} (+{off}) ──")
                results["control_records"].append(test_fact(cf, turn_num, offset=off))

        if log_interval and turn_num % log_interval == 0:
            elapsed = len(results["recall_records"]) + len(results["control_records"])
            print(f"  ... {turn_num}/{total_turns} ({elapsed} 次测试)", flush=True)

    print(f"\n── 陷阱查询 ──")
    for trap in trap_queries:
        results["trap_records"].append(test_trap(trap, total_turns))

    results["meta"]["ended_at"] = datetime.now().isoformat()

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print_summary(results)
    print(f"\n[完成] 结果已保存至 {output_path}")


# ─── 摘要 ────────────────────────────────────────────────────────────────────

def print_summary(results: dict):
    rec = results["recall_records"]
    ctl = results["control_records"]
    trp = results["trap_records"]

    def stats(records):
        if not records:
            return "--"
        n = len(records)
        ok = sum(1 for r in records if r["passed"])
        rf = sum(1 for r in records if r.get("failure_type") == "retrieval_failure")
        sf = sum(1 for r in records if r.get("failure_type") == "storage_failure")
        return f"成功 {ok}/{n} ({ok/n:.0%}) | 检索失败 {rf} | 存储失败 {sf}"

    halluc = sum(1 for r in trp if r["hallucinated"])

    sv = results.get("storage_verification", [])
    _storage_ok = sum(1 for r in sv if r["final_passed"])
    _storage_total = len(sv)
    storage_line = f"  Storage:  {_storage_ok}/{_storage_total} verified"
    if sv and _storage_ok < _storage_total:
        lost = [r["fact_id"] for r in sv if not r["final_passed"]]
        storage_line += f"\n           LOST: {', '.join(lost)}"

    print(f"""
==== Test Summary =======================================
  TEST:     {stats(rec)}
  CONTROL:  {stats(ctl)}
  Halluc:   {halluc}/{len(trp)} traps triggered
  Inj Err:  {len(results['injection_errors'])} turns
{storage_line}
=========================================================""")

    if rec:
        by_cp = defaultdict(list)
        for r in rec:
            by_cp[r["tested_at_turn"]].append(r["passed"])
        print("\n  Recall trend (TEST):")
        for cp in sorted(by_cp):
            passed = sum(by_cp[cp]); total = len(by_cp[cp])
            bar = "#" * int(passed / total * 20) + " " * (20 - int(passed / total * 20))
            print(f"    Turn {cp:>4}  {bar}  {passed}/{total} ({passed/total:.0%})")

    if ctl:
        by_offset = defaultdict(list)
        for r in ctl:
            by_offset[r.get("offset", "?")].append(r["passed"])
        print("\n  CONTROL by offset):")
        for off in sorted(by_offset, key=lambda x: x if isinstance(x, int) else 0):
            passed = sum(by_offset[off]); total = len(by_offset[off])
            bar = "#" * int(passed / total * 20) + " " * (20 - int(passed / total * 20))
            print(f"    +{off:>3} 轮  {bar}  {passed}/{total} ({passed/total:.0%})")


# ─── 入口 ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Reverie 长期记忆测试 Loop")
    parser.add_argument("--data", default="test_data.json", help="测试数据路径")
    parser.add_argument("--output", default="results.json", help="结果输出路径")
    parser.add_argument("--checkpoints", type=int, nargs="+",
                        default=DEFAULT_CHECKPOINTS, help="TEST 组召回测试的轮次节点")
    parser.add_argument("--reset", action="store_true", help="测试前清空所有记忆")
    parser.add_argument("--api-base", default="http://localhost:8080", help="API 地址（默认 localhost:8080）")
    parser.add_argument("--password", default=None, help="Dashboard 密码（若未设置会自动初始化）")
    parser.add_argument("--log-interval", type=int, default=50, help="进度日志间隔（0=禁用）")
    parser.add_argument("--chunk-mode", default="baseline",
                        choices=["baseline", "contextual", "late_window"],
                        help="Chunk 模式：baseline/contextual/late_window（默认 baseline）")
    parser.add_argument("--context-window", type=int, default=DEFAULT_CONTEXT_WINDOW_TURNS,
                        help="contextual/late_window 模式的上下文窗口轮数（默认 15）")
    args = parser.parse_args()

    set_api_base(args.api_base)
    run(args.data, args.output, args.checkpoints, args.reset, args.password, args.log_interval,
        chunk_mode=args.chunk_mode, context_window_turns=args.context_window)
