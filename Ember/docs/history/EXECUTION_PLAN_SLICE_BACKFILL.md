# 执行计划：切片补跑（脚本 + 前端批量切片按钮）

> 背景：批量导入用 apply_slice=false 入库了 14 条链，import_meta.slice_status
> 全部停在 pending。幂等跳过导致重跑批量导入不会补切片，需要独立补跑通道。
> 已有单链端点：POST /api/chains/{chain_id}/slice（vault.py），复用其逻辑。

## S1：补切片脚本 tools/backfill_slices.py

新建文件，完整代码如下（可直接使用，按需微调）：

```python
# Backfill topic slices for imported chains stuck in pending/failed.
# Usage:
#   python tools/backfill_slices.py            # slice all pending/failed import chains
#   python tools/backfill_slices.py --dry-run  # list only
#   python tools/backfill_slices.py --group mg_xxx   # limit to one memory group
#   python tools/backfill_slices.py --status pending failed  # which states to retry
from __future__ import annotations
import argparse, asyncio, io, os, sys, time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in ("core", "stores", "wander", "."):
    p = os.path.join(_root, _d)
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

from utils import load_config
from chain_store import ChainStore
from import_conversation import ImportConversationPipeline


def find_targets(chains: ChainStore, statuses: set[str], group_id: str | None):
    out = []
    for ch in chains.list_all():
        cid = str(ch.get("id") or "")
        if not cid or cid.startswith("live_"):
            continue
        if not str(ch.get("source") or "").startswith("import"):
            continue
        if group_id and str(ch.get("memory_group_id") or "") != group_id:
            continue
        meta = ch.get("import_meta") or {}
        if str(meta.get("slice_status") or "") in statuses:
            out.append((cid, str(ch.get("title") or "")[:40],
                        len(ch.get("nodes") or []), meta.get("slice_status")))
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default=None)
    ap.add_argument("--status", nargs="+", default=["pending", "failed"])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    config = load_config()
    ember_embedding = None
    try:
        from ember_embedding import EmberEmbeddingStore
        ember_embedding = EmberEmbeddingStore(config)
    except Exception as e:
        print(f"[warn] embedding store unavailable, cards will lack vectors: {e}")

    chains = ChainStore(config)
    targets = find_targets(chains, set(args.status), args.group)
    print(f"targets: {len(targets)}")
    for cid, title, n, st in targets:
        print(f"  {cid}  [{st}]  nodes={n}  {title}")
    if args.dry_run or not targets:
        return

    pipeline = ImportConversationPipeline(config, ember_embedding=ember_embedding)
    ok = fail = 0
    for i, (cid, title, n, _st) in enumerate(targets, 1):
        t0 = time.time()
        print(f"[{i}/{len(targets)}] slicing {cid} ({n} nodes) {title} ...", flush=True)
        try:
            r = await pipeline.run_slice_now(cid)
            status = r.get("slice_status")
            print(f"    -> {status} cards={r.get('card_count', 0)} "
                  f"({time.time() - t0:.0f}s)")
            ok += status == "done"
            fail += status != "done"
            if r.get("validation_errors"):
                print(f"    validation: {r['validation_errors'][:3]}")
        except Exception as e:
            fail += 1
            print(f"    -> EXCEPTION {e}")
    print(f"done: ok={ok} fail={fail}")


if __name__ == "__main__":
    asyncio.run(main())
```

注意事项：
- 顺序执行（LLM 切片本身是瓶颈，并发会触发限流）；97 节点大链单条可能 3-5 分钟。
- 运行环境需有 REVERIE_API_KEY（topic_slicing 用 deepseek-chat）。
- run_slice_now 内部已处理 failed 状态回写，脚本可反复重跑，done 的链不会重切。

验收：跑一遍后所有 import 链 slice_status=done；任选一组在 UI 组视图能看到卡片；
语义检索能命中新卡。

## S2：后端批量切片端点

文件：routers/vault.py

```
POST /api/import/slice/backfill
Body: {"group_id": "mg_xxx"(可选), "statuses": ["pending","failed"](默认)}
```

- 复用 S1 的 find_targets 逻辑（可把该函数放进 core/import_conversation.py 导出共用）。
- 对每条目标链 asyncio.create_task(pipeline._run_slice_job(cid)) —— 注意：
  **逐条 await 串行执行**（起一个总任务，内部 for 循环 await），不要并发全开。
- 立即返回 {"queued": N, "chain_ids": [...]}，进度由前端轮询现有数据获得
  （链的 import_meta.slice_status 已在 /api/memory-groups/{gid}/vault 返回）。
- 认证：走默认中间件，不加豁免。

## S3：前端批量切片按钮

文件：frontend/src/components/memoryVault/*（组列表工具栏）+ lib/api.ts

1. api.ts 增加 `sliceBackfill(groupId?: string)` → POST /api/import/slice/backfill。
2. 记忆库组列表工具栏加按钮「补切片」：
   - 仅当存在 slice_status ∈ {pending, failed} 的导入链时可点
     （组列表项已带 import_meta 摘要则直接判断；没有就让 S2 返回 targets 数，
     按钮常显、点击后无目标时提示"没有待切片的链"）。
   - 点击后调 sliceBackfill()，显示"已排队 N 条链"。
   - 进度展示：沿用现有单链切片的轮询机制（组视图里已有 slice_status 展示），
     列表页轮询 15s 间隔刷新组列表即可，全部 done 后停止轮询并提示完成。
3. 组详情页同样加单组「补切片」入口，传 group_id。

验收：UI 点击后按钮进入进行中状态，切片完成后组卡片数变化可见；
重复点击不产生重复卡片（done 链被跳过）。

## 提交顺序

S1（脚本，独立可用）→ S2（端点）→ S3（前端）。commit 前缀 feat(slice)。
