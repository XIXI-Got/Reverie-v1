#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Import Shenyan corpus as a new memory group via Ember TopicSlicer.

Does not touch test/data-memory-lab (live-slice baseline).
v1 keeps test/data-memory-topic; v2 writes test/data-memory-topic-v2.

Usage:
  python test/import_topic_corpus.py --force
  python test/import_topic_corpus.py --variant v2 --force
  python test/import_topic_corpus.py --resume
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.dirname(TOOLS_DIR)
ROOT = os.path.dirname(TEST_DIR)
sys.path.insert(0, TEST_DIR)
sys.path.insert(0, TOOLS_DIR)
from _paths import OUTPUT_DIR  # noqa: E402

_CORPUS_QA = os.path.join(OUTPUT_DIR, "corpus_qa")

for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
sys.path.insert(0, ROOT)

from lab_store import (  # noqa: E402
    ensure_lab_dir,
    lab_status,
    topic_lab_dir,
    topic_lab_v2_dir,
    topic_lab_variant_dir,
    wipe_lab_store,
)
from inject_corpus import (  # noqa: E402
    TEST_BANNER_AI,
    TEST_BANNER_USER,
    load_rounds,
)

VARIANTS = {
    "v1": {
        "lab": topic_lab_dir,
        "out": os.path.join(_CORPUS_QA, "topic_inject.json"),
        "cards": os.path.join(_CORPUS_QA, "topic_cards.json"),
        "conv_title": "【测试语料】沈砚·全年对话（话题转换切片）",
        "group_label": "【测试语料】沈砚·话题切片",
        "group_id": "mg_shenyan_topic",
        "source": "import:test_corpus_topic",
        "chain_summary": "测试语料。按 Ember 话题转换规则切片。不是真实记忆。",
        "window": None,
        "overlap": None,
        "min_chars": None,
        "max_nodes": None,
    },
    "v2": {
        "lab": topic_lab_v2_dir,
        "out": os.path.join(_CORPUS_QA, "topic_inject_v2.json"),
        "cards": os.path.join(_CORPUS_QA, "topic_cards_v2.json"),
        "conv_title": "【测试语料】沈砚·全年对话（话题转换切片 v2）",
        "group_label": "【测试语料】沈砚·话题切片 v2",
        "group_id": "mg_shenyan_topic_v2",
        "source": "import:test_corpus_topic_v2",
        "chain_summary": "测试语料。按 Ember 话题转换规则 v2（同日合并、窗口重叠）切片。不是真实记忆。",
        "window": 20,
        "overlap": 2,
        "min_chars": 400,
        "max_nodes": 8,
    },
}


def _suffixed_spec(suffix: str) -> dict:
    """Build a variant spec that slices into a fresh lab dir, leaving baselines intact.

    Used for A/B slicing experiments: every new slice gets its own
    data-memory-topic-<suffix> dir + topic_inject_<suffix>.json, so rerunning
    never overwrites a previous (e.g. v2) baseline.
    """
    safe = (suffix or "").strip().strip("-").replace("/", "_").replace("\\", "_")
    if not safe:
        raise ValueError("--suffix must not be empty")
    return {
        "lab": lambda: topic_lab_variant_dir(safe),
        "out": os.path.join(_CORPUS_QA, f"topic_inject_{safe}.json"),
        "cards": os.path.join(_CORPUS_QA, f"topic_cards_{safe}.json"),
        "conv_title": f"【测试语料】沈砚·全年对话（话题转换切片 {safe}）",
        "group_label": f"【测试语料】沈砚·话题切片 {safe}",
        "group_id": f"mg_shenyan_topic_{safe}",
        "source": f"import:test_corpus_topic_{safe}",
        "chain_summary": f"测试语料。按 Ember 话题转换规则切片（{safe}）。不是真实记忆。",
        "window": 20,
        "overlap": 2,
        "min_chars": 400,
        "max_nodes": 8,
    }


def _setup_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
            return
        except Exception:
            pass
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


def _bind(lab: str) -> str:
    ensure_lab_dir(lab)
    os.environ["REVERIE_BUCKETS_DIR"] = lab
    os.environ["EMBER_LAB_STORE"] = "1"
    return lab


def _corpus_rounds() -> list[dict]:
    rows = [
        {
            "round": 0,
            "user": TEST_BANNER_USER,
            "assistant": TEST_BANNER_AI,
            "user_turn_id": "TEST-BANNER",
            "ai_turn_id": "",
        }
    ]
    for i, row in enumerate(load_rounds(), start=1):
        rows.append({
            "round": i,
            "user": row["user"],
            "assistant": row["assistant"],
            "user_turn_id": row.get("user_turn_id") or "",
            "ai_turn_id": row.get("ai_turn_id") or "",
        })
    return rows


def _mapping(rounds: list[dict]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for i, row in enumerate(rounds, start=1):
        if row.get("user_turn_id"):
            mapping[row["user_turn_id"]] = i
        if row.get("ai_turn_id"):
            mapping[row["ai_turn_id"]] = i
    return mapping


async def _noop_style(*_a, **_k):
    return None


def _dump_cards(store, path: str) -> list[dict]:
    cards = sorted(store.list_all(), key=lambda c: int(c.get("node_start") or 0))
    rows = []
    for c in cards:
        body = str(c.get("content") or c.get("excerpt") or "")
        rows.append({
            "id": c.get("id"),
            "node_start": c.get("node_start"),
            "node_end": c.get("node_end"),
            "n_nodes": len(c.get("node_order") or []) or (
                int(c.get("node_end") or 0) - int(c.get("node_start") or 0) + 1
            ),
            "chars": len(body),
            "title": c.get("title"),
            "summary": c.get("summary"),
            "category": c.get("category"),
            "labels": c.get("topic_labels") or [],
        })
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"n": len(rows), "rows": rows}, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return rows


def _stamp_card_months(store, mapping: dict) -> int:
    """给每张卡写 month_min / month_max（检索内时间索引预过滤用）。

    从 turn_id_to_node 反推每个 node 的 turn_id → 日历月份，卡取 node 范围内的
    月份区间。与评测 harness 的 card_months 完全同源；后续 import 无需再回填。
    """
    from memory_match import turn_month_from_id

    node_to_tids: dict[int, list[str]] = {}
    for tid, node in mapping.items():
        node_to_tids.setdefault(int(node), []).append(tid)
    updated = 0
    for c in store.list_all():
        months: set[int] = set()
        for n in range(int(c.get("node_start") or 0), int(c.get("node_end") or 0) + 1):
            for tid in node_to_tids.get(n, []):
                m = turn_month_from_id(tid)
                if m:
                    months.add(m)
        if months:
            c["month_min"] = min(months)
            c["month_max"] = max(months)
            store.save(c)
            updated += 1
    return updated


async def _strip_banner_card(store, cfg) -> dict | None:
    """剥离测试标记 banner（node 1）卡：重算节点范围/正文，再用 LLM 重新标注。

    TopicSlicer 会把 banner（"这是测试语料"声明，node 1）与后续首个话题
    （晨跑/冲咖啡，node 2-4）切进同一张卡，且 LLM 标题被 banner 文本主导成
    「测试语料说明」，导致 Q082/Q085 的 gold 原文被锁在标题无关的卡里。
    这里把 node 1 从卡中移除，用剩余正文走 LLM 重新生成标题/摘要/向量。
    （不能用本地 title_and_summary_from_text：它只取对话第一句，质量差，
    会生成「我今天起来的时候天还挺暗的」这种不含主题词的标题。）
    """
    cards = store.list_all()
    target = None
    for c in cards:
        if 1 in [int(x) for x in (c.get("node_order") or [])]:
            target = c
            break
    if not target:
        print("[topic-import] banner card not found (node 1 already isolated)", flush=True)
        return None
    cid = str(target.get("id") or "")
    chain_id = str(target.get("chain_id") or "")
    old_order = [int(x) for x in (target.get("node_order") or [])]
    new_order = [x for x in old_order if x != 1]
    if not new_order:
        print("[topic-import] banner card has no real content, keep as-is", flush=True)
        return None
    excerpt = store.build_excerpt(chain_id, new_order, max_chars=0)
    target["node_order"] = new_order
    target["node_start"] = min(new_order)
    target["node_end"] = max(new_order)
    target["excerpt"] = excerpt
    target["content"] = excerpt
    target["annotate_status"] = "pending"
    target["annotate_attempts"] = 0
    store.save(target)
    try:
        from ember_embedding import EmberEmbeddingStore

        emb = EmberEmbeddingStore(cfg)
        await emb.delete_embedding(cid)
        from live_card_annotate import annotate_card

        await annotate_card(cid, config=cfg, ember_embedding=emb)
    except Exception as e:
        print(f"[topic-import] re-annotate banner card failed: {e}", flush=True)
    updated = store.get(cid) or target
    print(
        f"[topic-import] stripped banner: card {cid} nodes {old_order} -> {new_order} "
        f"title={updated.get('title')!r}",
        flush=True,
    )
    return updated


def _apply_variant_config(cfg: dict, spec: dict) -> dict:
    ts = cfg.setdefault("topic_slicing", {})
    if spec.get("window") is not None:
        ts["slice_window_nodes"] = int(spec["window"])
    if spec.get("overlap") is not None:
        ts["slice_window_overlap"] = int(spec["overlap"])
    if spec.get("min_chars") is not None:
        ts["min_chars_per_card"] = int(spec["min_chars"])
    if spec.get("max_nodes") is not None:
        ts["max_nodes_per_card"] = int(spec["max_nodes"])
    ts["enforce_batch_coverage"] = True
    return cfg


async def import_topic(*, force: bool, resume: bool, variant: str, suffix: str = "") -> dict:
    spec = _suffixed_spec(suffix) if suffix else VARIANTS[variant]
    lab = _bind(spec["lab"]())
    from utils import load_config
    from card_store import CardStore
    from chain_store import ChainStore
    from import_conversation import ImportConversationPipeline

    cfg = _apply_variant_config(load_config(), spec)
    cards_dir = os.path.join(lab, "cards")
    already = os.path.isdir(cards_dir) and any(
        fn.endswith(".json") for fn in os.listdir(cards_dir)
    )
    if already and not force and not resume:
        store = CardStore(cfg)
        cards = store.list_all()
        print(f"[topic-import] reuse {len(cards)} cards in {lab}", flush=True)
        return {"reused": True, "card_count": len(cards), "buckets": lab, "variant": variant}

    if force and os.path.isdir(lab):
        wipe_lab_store(lab)
        ensure_lab_dir(lab)
        cfg = _apply_variant_config(load_config(), spec)

    rounds = _corpus_rounds()
    # 传 ember_embedding，让 TopicSlicer 在切片时直接生成卡向量。
    # 否则 _embed_card 会因 ember_embedding=None 跳过，切片后向量库为空，
    # 检索退化为纯文本（之前 470 卡只有 1 张向量就是此 bug）。
    from ember_embedding import EmberEmbeddingStore

    emb = EmberEmbeddingStore(cfg)
    pipe = ImportConversationPipeline(cfg, ember_embedding=emb)
    pipe.keep_recent_turns = 0
    pipe._maybe_attach_style_profile = _noop_style  # type: ignore[method-assign]
    chains = ChainStore(cfg)
    existing = None
    for ch in chains.list_all():
        if str(ch.get("source") or "") == spec["source"]:
            existing = ch
            break

    if existing and not force:
        chain_id = str(existing.get("id") or "")
        gid = existing.get("memory_group_id") or spec["group_id"]
        print(f"[topic-import] resume chain={chain_id}", flush=True)
    else:
        print(f"[topic-import] {variant} importing {len(rounds)} rounds…", flush=True)
        res = await pipe.import_rounds(
            rounds,
            title=spec["conv_title"],
            apply_slice=False,
            memory_group_label=spec["group_label"],
            memory_group_id=spec["group_id"],
            source=spec["source"],
            source_ref="shenyan-pilot",
        )
        chain_id = res["chain_id"]
        gid = res.get("memory_group_id") or spec["group_id"]

    chain = chains.get(chain_id) or {}
    chain["summary"] = spec["chain_summary"]
    chains.save(chain)
    print(
        f"[topic-import] chain={chain_id} group={gid} "
        f"nodes={len(chain.get('nodes') or [])} "
        f"window={cfg['topic_slicing'].get('slice_window_nodes')} "
        f"overlap={cfg['topic_slicing'].get('slice_window_overlap')}",
        flush=True,
    )
    print(
        "[topic-import] TopicSlicer using stores/docs/topic_slicing_rules.md",
        flush=True,
    )
    out = await pipe.run_slice_now(chain_id, use_slice_cache=resume)
    print(
        f"[topic-import] slice={out.get('slice_status')} "
        f"cards={out.get('card_count')} errors={out.get('validation_errors')}",
        flush=True,
    )
    if out.get("slice_status") == "failed":
        raise RuntimeError(out.get("slice_error") or "topic slice failed")

    updated = chains.get(chain_id) or {}
    updated["summary"] = spec["chain_summary"]
    chains.save(updated)

    store = CardStore(cfg)
    await _strip_banner_card(store, cfg)
    rows = _dump_cards(store, spec["cards"])
    payload = {
        "buckets": lab,
        "variant": variant,
        "conv_title": spec["conv_title"],
        "group_label": spec["group_label"],
        "memory_group_id": gid,
        "chain_id": chain_id,
        "rounds": len(rounds),
        "card_count": len(rows),
        "slice_status": out.get("slice_status"),
        "validation_errors": out.get("validation_errors") or [],
        "prompt": "stores/docs/topic_slicing_rules.md",
        "slice_window_nodes": cfg["topic_slicing"].get("slice_window_nodes"),
        "slice_window_overlap": cfg["topic_slicing"].get("slice_window_overlap"),
        "min_chars_per_card": cfg["topic_slicing"].get("min_chars_per_card"),
        "turn_id_to_node": _mapping(rounds),
    }
    os.makedirs(os.path.dirname(spec["out"]), exist_ok=True)
    with open(spec["out"], "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"[topic-import] {len(rounds)} rounds -> {len(rows)} cards", flush=True)
    print(f"[topic-import] wrote {spec['out']}", flush=True)
    for r in rows[:8]:
        print(
            f"  #{r['node_start']}-{r['node_end']} ({r['chars']}字) {r['title']}",
            flush=True,
        )

    from _fill_topic_gaps import fill_topic_gaps
    gap = await fill_topic_gaps(
        lab=lab,
        source=spec["source"],
        inject_path=spec["out"],
        cards_path=spec["cards"],
    )
    if gap.get("added"):
        print(f"[topic-import] gap-fill added {gap['added']}", flush=True)
    n_stamp = _stamp_card_months(store, _mapping(rounds))
    print(f"[topic-import] stamped month_min/month_max on {n_stamp} cards", flush=True)
    return payload


def main() -> int:
    _setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--variant", choices=sorted(VARIANTS), default="v1")
    ap.add_argument(
        "--suffix",
        default="",
        help=(
            "slice into a fresh data-memory-topic-<suffix> lab dir + "
            "topic_inject_<suffix>.json, leaving existing baselines intact "
            "(e.g. --suffix coarse363)"
        ),
    )
    args = ap.parse_args()
    suffix = (args.suffix or "").strip()
    spec = _suffixed_spec(suffix) if suffix else VARIANTS[args.variant]
    print(lab_status(spec["lab"]()), flush=True)
    asyncio.run(import_topic(
        force=bool(args.force),
        resume=bool(args.resume),
        variant=args.variant,
        suffix=suffix,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
