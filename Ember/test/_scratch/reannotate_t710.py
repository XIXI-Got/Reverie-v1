#!/usr/bin/env python3
"""重标注 T710 store 全部卡（专有值保留规则生效后）：
- 备份原标注（title/summary/labels/status 存 reannotate_backup.json）
- 清 annotate_status=stale → annotate_card 重新 LLM 标注（标注规则已加专有值保留）
- 逐卡记录新旧标题对比
用法: python test/reannotate_t710.py
"""
import asyncio
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("core", "stores", "wander"):
    sys.path.insert(0, os.path.join(ROOT, sub))
os.environ["REVERIE_BUCKETS_DIR"] = os.path.join(ROOT, "test", "data-t710-buckets")

from utils import load_config  # noqa: E402
from card_store import CardStore  # noqa: E402
from live_card_annotate import annotate_card  # noqa: E402

BACKUP = os.path.join(ROOT, "test", "output", "t710", "reannotate_backup.json")


async def main() -> int:
    cfg = load_config()
    store = CardStore(cfg)
    cards = store.list_all()
    targets = [c for c in cards if str(c.get("annotate_status") or "") == "done"]
    print(f"[reann] 待重标注 done 卡: {len(targets)}", flush=True)

    backup = {c["id"]: {"title": c.get("title"), "summary": c.get("summary"),
                        "topic_labels": c.get("topic_labels")} for c in targets}
    json.dump(backup, open(BACKUP, "w", encoding="utf-8"), ensure_ascii=False)

    rows = []
    for i, c in enumerate(targets, 1):
        cid = c["id"]
        old_title = c.get("title")
        # 清状态强制重标注
        c["annotate_status"] = "stale"
        store.save(c)
        try:
            await annotate_card(cid, config=cfg)
        except Exception as e:
            print(f"[reann] {cid[:14]} 失败: {e}", flush=True)
            continue
        new = store.get(cid)
        rows.append({"id": cid, "old_title": old_title, "new_title": new.get("title"),
                     "summary": str(new.get("summary") or "")[:80]})
        if i % 20 == 0 or i == len(targets):
            print(f"[reann] {i}/{len(targets)}", flush=True)

    out = os.path.join(ROOT, "test", "output", "t710", "reannotate_result.json")
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[reann] DONE -> {out}（备份 {BACKUP}）", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
