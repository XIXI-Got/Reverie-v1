# 项目清理 — 完工清单（工单 B）

**分支**：`temp/fix-zero-hit`  
**前置**：A3（+ 建议保留的 `routers/memories.py` 未提交增补：列表/详情 `category` / `title` / `chain_id`）  
**填报日期**：2026-09-25  

---

## 1. 范围

前端改读卡片字段；移除 demo / ingest / breath-debug / Review 注入审核；探索页改 `GET /api/cards/search`；类型 `BucketMeta` → `MemoryListItem`，`useBucketsQuery` → `useMemoriesQuery`。

---

## 2. 主要变更

| 区域 | 内容 |
|------|------|
| `frontend/src/lib/api.ts` | `MemoryListItem`、`mapMemoryToMemoryListItem`、`api.memories()`、`searchCards()`；删 demo/ingest/breath-debug 类型与方法；`TracePayload` / `CreateMemoryPayload` 卡片字段 |
| `frontend/src/lib/queries.ts` | `queryKeys.memories`、`useMemoriesQuery`、`memoryDetailToListRaw` |
| `App.tsx` / `MemoryHubPage` | 去 review tab；`LEGACY_REDIRECT.review` → vault |
| `MemoriesPage` | `domain` 筛选 → `category` |
| `MemoryCard` / `MemoryDetailPanel` | 去 v/a、resolved/digested、mood UI |
| `SearchPage` | `api.searchCards` 替代已删 `/api/query` |
| `NetworkPage` | 去 `n.resolved` 透明度与 tooltip |
| `TestPage` | 仅 lab wipe + 日志 |
| 删除 | `ReviewPage.tsx`、`lib/testScenarios.ts` |
| `index.css` | 去 `.va-dot*` / `.skeleton-dot|va` / `.mood-*`；加 `.tag-pill-category`、`.skeleton-pill` |
| `locales/zh.ts`、`en.ts` | 同步删键；加 `memories.categoryField` / `chainField` |
| `routers/memories.py` | （若工作区已有）列表/详情追加 `category` / `title` / `chain_id` |

---

## 3. 验收

```text
cd frontend && npm run build          → 0 error ✓

rg "valence|arousal|digested|resolved|bucket_type|/api/demo|/api/ingest|/api/dedup|breath-debug" frontend/src
→ 0 ✓

rg "\bresolved\b" frontend/src       → 0（不含 memory_budget_resolved）✓

python test/golden_regression.py      → 13/13 ✓
python test/run_ember_recall_eval.py --k 1,3,5,10,20 --out-name cleanup_B
→ @3=66.2%, @20=93.2%（与基线一致）✓
python -c "import api; import server" ✓
```

**记忆页卡片数 = GET /api/cards 数**：需在 API 运行时对比 `GET /api/memories` 分页 total 或 legacy 列表 `memories.length` 与 `GET /api/cards` 的 `cards.length`（同一 auth 下应一致）。

---

## 4. 建议 commit / tag（不 push）

```text
git add frontend/ routers/memories.py   # 若有后端增补
git commit -m "cleanup(B): frontend memory list aligns with card fields"
git tag cleanup-B-20260925
```

---

## 5. 下一批（按你方顺序）

| 顺序 | 工单 | 要点 |
|------|------|------|
| 1 | **C** | `core/buckets/` 数据清理、CardStore 孤儿 `.lock`、`integrity.py` 日志轮转 |
| 2 | **D** | YAML 死键；`chains.surfacing_fuzzy_fallback`、`decay.skip_startup_cycle`、`decay.threshold`；`decay.domain_multipliers` 只留顶层 |
| 3 | **E** | 单独飞；E1 git mv；E2 `!test/data/`；E3 删 `test/data-*-buckets/`（与 C 二选一） |
| 4 | **F** | 文档归档 |
| 5 | **G** | breath→emerge 命名 |

E 期间避免并行改 `test/` 结构。
