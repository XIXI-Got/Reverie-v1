# 项目清理 — 完工清单（工单 0 + A1–A4）

**分支**：`temp/fix-zero-hit`  
**基线 Tag**：`cleanup-baseline-20260924`  
**计划文档**：`EXECUTION_PLAN_PROJECT_CLEANUP.md`  
**填报日期**：2026-09-25  

---

## 1. 工单完成状态

| 工单 | 标题 | 状态 | 说明 |
|------|------|------|------|
| 0 | 护栏与基线 | ✅ | Tag + `test/output/cleanup_baseline/BASELINE.md`；本阶段按计划未单独 commit |
| A1 | 抽离 `search_for_surfacing` | ✅ | `core/surfacing_hub.py`；链浮现/路由改走卡片检索 |
| A2 | `memory_service` 卡片化 | ✅ | hold/breath/recall/pulse/wander/spread/trace 数据层走 CardStore |
| A3 | REST routers 改读卡片 | ✅ | `memories` / `breath` / `network` / `health` / `maintenance`；删 `ingest` / `demo` 路由 |
| A4 | MCP `server.py` 旧 hooks | ✅ | breath/dream hook、/health、工具层去桶引擎；删 `/ingest` |
| A5 | 删桶引擎文件 + deps | ✅ | 见 `COMPLETION_CHECKLIST_A5.md`；commit `cleanup(A5)`，tag `cleanup-A5-done` |
| A6 | DecayManager domain_multipliers | ✅ | 见 `COMPLETION_CHECKLIST_A6.md`；commit `cleanup(A6)`，tag `cleanup-A6-done` |
| B–G | 前端/配置/测试/命名 | ⏳ 未做 | |

---

## 2. A4 变更摘要（本批收尾）

**文件**：`server.py`

| 项 | 处置 |
|----|------|
| 依赖引用 | 移除 `bucket_mgr` / `decay_engine` / `dedup_engine` / `embedding_engine` / `ingest_engine` / `dehydrator`；改用 `card_store`、`card_decay`、`memory_service` |
| `GET /health`（MCP 自定义） | 卡片数 = `card_store.list_ids()`（过滤 `_` 前缀）；响应含 `cards` |
| `/breath-hook` | `memory_service.breath_data(...)` + 可选 `card_decay.ensure_started()` |
| `/dream-hook` | `memory_service.recall_data()` 格式化输出 |
| `POST /ingest` | **已删除** |
| MCP `emerge` / `hold` | `card_decay.ensure_started()` 替代 `decay_engine` |
| MCP `pulse` | `decay_running` 来自 `card_decay._running` |
| MCP `trace` | **仍为暂停占位**（与 A2 计划一致，避免 emerge 测试期改卡） |

**未使用 import 清理**：去掉 `random` 及桶摘要相关 `utils`；去掉未用的 `format_trace_text`。

---

## 3. 验收命令与结果（A4 后复跑）

```text
# A4 专用 rg（server.py）
rg -n "bucket_mgr|decay_engine|dedup_engine|embedding_engine|ingest" server.py
→ 0 匹配（exit 1）

python -c "import api"          → OK
python -c "import server"       → OK

python test/golden_regression.py
→ 13/13 PASS（bucket_search 8 + active_query 2 + card_match 3）

python test/run_ember_recall_eval.py --k 1,3,5,10,20 --out-name cleanup_A4
→ @3 combined=66.2%（与基线一致）；@20=93.2%；L1=104/105
→ 报告：test/output/corpus_qa/cleanup_A4.md
```

与基线 `BASELINE.md` 对比：**Recall combined@3 / @20 均在 ±0.5pt 内**（数值与基线相同）。

---

## 4. 各工单主要 touched 文件（供 diff 审阅）

### A1
- 新增：`core/surfacing_hub.py`
- 修改：`core/chain_surfacing.py`，`routers/deps.py`，`core/chat_engine.py`，`core/memory_service.py`，`routers/breath.py`

### A2
- 修改：`core/memory_service.py`，`routers/deps.py`（MemoryService 构造），`core/tool_formatters.py`

### A3
- 修改：`routers/memories.py`，`routers/breath.py`，`routers/network.py`，`routers/health.py`，`routers/maintenance.py`，`api.py`，`routers/__init__.py`
- 删除：`routers/ingest.py`，`routers/demo.py`

### A4
- 修改：`server.py`

---

## 5. 计划内 rg 断言（已完成段）

| 断言 | 结果 |
|------|------|
| `search_for_surfacing` 仅桶模块定义（A1） | ✅ |
| `memory_service.py` 桶路径关键词 0（A2） | ✅ |
| `routers/`（不含 `deps.py`）桶关键词 0（A3） | ✅ |
| `server.py` 桶/ingest 关键词 0（A4） | ✅ |

---

## 6. 已知遗留（非本批范围，审核知悉即可）

1. **`routers/deps.py`**：仍初始化 `BucketManager`、`DecayEngine`、`IngestEngine` 等 → **A5** 删除文件并瘦身 deps。
2. **MCP `trace` 工具**：暂停执行，未接 `memory_service.trace_data`（计划 A2 选项 b 或后续恢复）。
3. **REST 字段兼容**：`/api/memories` 等仍输出桶时代字段名（`bucket_id` 别名等）→ **工单 B** 前端与映射。
4. **Golden 仍含 10 条 bucket/active 用例** → **工单 E3** 后目标仅 `card_match` 13/13。
5. **运行中 API**：若本地已起旧进程，需重启 `python api.py` 才能看到 A3/A4 行为。
6. **Embedding 配置告警**：stored model 与 config 不一致（与清理无关，日志 WARN）。

---

## 7. 建议下一批（审核通过后）

1. **A5** — 删桶引擎 + `deps.py` + 附录 B 全量 rg  
2. **A6** — `DecayManager.domain_multipliers`  
3. **B** — 前端去掉 demo/ingest/breath-debug；字段对齐  
4. 各工单后继续跑：Golden + Recall +（动前端时）`npm run build`

---

## 8. 提交说明（可选）

计划建议 commit 前缀 `cleanup(Ax): ...`；本清单**不代替** git commit，是否提交由仓库维护者决定。
