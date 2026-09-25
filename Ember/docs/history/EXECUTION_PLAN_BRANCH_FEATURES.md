# Ember 分支功能整理 — 执行计划（可分发）

> 状态：**待拍板 → 执行**。前置：项目清理计划已闭环（tag `cleanup-F2-20260925`，旧桶轨已全部退役）。
> 本计划只处理「主线以外的功能」：留 / 并 / 冻结 / 退役，**不改主线检索与切卡行为，不改 UI 视觉**。
> 完成后本文件 → `docs/history/`，并以 §1 的功能矩阵为底稿写 README / 产品介绍。

---

## 0. 阅读须知

### 0.1 五种处置的定义

| 处置 | 含义 | 代码 | 配置 | UI 入口 |
|------|------|------|------|---------|
| **主线** | 聊天默认路径必经 | 保留 | 保留 | 保留 |
| **支线（可开关）** | 独立入口 / 独立开关，默认可关 | 保留 | 必须有且只有一个 `xxx.enabled` 总闸 | 保留，闸关时隐藏 |
| **冻结** | 代码留、入口收 | 保留 | 总闸默认 `false` | 从前端移除入口 |
| **合并** | 功能并入主线某模块 | 搬 / 删重复 | 删旧键 | — |
| **退役** | 删除 | `git rm` | 删键 | 删 |

### 0.2 决策点（执行前由维护者勾选；未勾选按「建议」执行）

| # | 议题 | 建议 | 备选 |
|---|------|------|------|
| D1 | `desktop-widget/`（实为 DeepSeek Harness 的桌面壳，连 `127.0.0.1:3080`，与 Ember 无任何 API 交互） | **退役出 Ember**：`git mv` 到父仓 `Reverie-v1/desktop-widget/` | 直接删 |
| D2 | 前端「冲突确认」（`ConflictConfirmPanel`、`/api/conflicts/report`、`/api/facts/confirm`）：**后端没有这两个路由** | **退役前端半成品**，需求记入 `CHORE_LIST` | 补后端（新行为，不在本计划） |
| D3 | 实验框架（`routers/experiments.py` + `agent_experiment.py` + `experiment_runner.py` + `experiments/_template.md`）：无前端消费者 | **退役**（项目模式 / 文件沙盒本体保留，见 D4） | 冻结 |
| D4 | 项目模式 / 文件沙盒（`project_store` `file_workspace` `version_log` `reindex`、MCP `file_*`、`/api/projects`） | **支线保留**，补一个总闸 `projects.enabled`（默认 `true`） | 冻结 |
| D5 | LLM 参与检索三开关（`query_expansion` / `concept_expand` / `llm_rerank`，全部 `enabled: false`） | **保留 `query_expansion` 为支线；`concept_expand` + `llm_rerank` 退役**（`RETRIEVAL_OVERVIEW` 结论：rerank 与引文精确匹配评测冲突） | 三个都冻结 |
| D6 | 人格校准线（`persona_*` 5 个文件 ≈145 KB、`PersonaCalibrationLab`、`style_profile` 挂在记忆组；`topic_mode` 会读它） | **支线保留**，确认 `persona.enabled` 一闸管住 REST / 导入自动附加 / `topic_mode` 读取 | 冻结 |
| D7 | 认知轨（`ember_store.py` + `stores/event_store` + `impression_store`，`cognitive.db`）：聊天每轮写事件 + 情绪均值；`emerge` 有事件通道；`DecayManager` 读用户衰减偏好 | **支线保留 + 补总闸 `cognitive.enabled`**；「与卡轨合并」记为后续议题，不在本计划做 | 现状不动 |
| D8 | 探索线（`wander` / `sleep` / `spread` / `network` 图）：前端 Network 页 + Config→测试台 + MCP 都在用 | **支线保留**；顺手修 wander 候选永远为空的 idle 语义（A6 备注） | 现状不动 |
| D9 | 设计稿：卡片因果链（`docs/history/EXECUTION_PLAN_CAUSAL_CHAIN.md`，未动代码） | **搬回 `docs/plans/`**（未完成不该在 history） | 留在 history |

### 0.3 护栏（每个工单结束都跑，任一变红不许 commit）

```powershell
cd F:\AI_Sandbox\Reverie-v1\Ember
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
python -c "import api, server"                                  # 两个进程都能 import
python test/eval/golden_regression.py                           # 13/13
python test/eval/run_ember_recall_eval.py --k 1,3,5,10,20 --out-name branch_<工单>   # @3 66.2% / @20 93.2%
python api.py   →  GET /api/health 200；POST /api/emerge 200      # 起得来
cd frontend; npm run build                                      # 动前端时
```

### 0.4 规则

- 一个工单一个 commit，前缀 `branch(Hx): …`；打 tag `branch-Hx-<日期>`；**不 push**。
- 退役前先 `rg` 确认消费者为 0；被删模块名不得再出现在代码里（注释除外）。
- 不动 `core/buckets/` 数据、不动 `test/data/`、不动 `surfacing.*` 检索参数。
- 每个工单写完工清单到 `docs/history/branch_checklists/COMPLETION_CHECKLIST_Hx.md`（进库）。

---

## 1. 现状盘点（功能矩阵）

> 消费者列以 `rg -l` 2026-09-25 复核；「入口」= 用户/模型能碰到的地方。

### 1.1 主线（不在本计划范围，列出只为对照）

| 功能 | 位置 | 入口 |
|------|------|------|
| 卡片文本打分 + 向量融合 | `card_surfacing` `memory_match` `surfacing_hub` | 聊天每轮、`/api/emerge`、MCP `emerge` |
| 链意图 / 叙事窗口 / 话题模式 / 存续态 / 记忆组隔离 | `chain_surfacing` `narrative_window` `topic_mode` `surface_state` `memory_scope` | 同上 |
| 实时切卡 + 异步标注 | `live_chain` `live_card_bridge` `live_card_annotate` | 聊天每轮 |
| 导入 / 批量导入 / 整链切片 / 记忆组 / 不可变锁 | `import_*` `topic_slicer` `memory_group_store` `routers/vault.py` | Import 页、Memory 页 |
| 卡片衰减 | `stores/decay_manager` `decay_reload` | 后台 24h；`/api/config`、场景预设 |
| 上下文预算 / 场景预设 | `context_budget` `routers/context.py` | Config 页 |
| 审计三件套 | `snapshot`(M1) `integrity`(M3) `version_log` `audit_hooks` | 后台 |
| 鉴权 | `dashboard_auth` `env_config` | 全部路由 |
| `/query`「查一下」命令、`@ref` 引用 | `memory_query` `ref_resolver` | 聊天 |
| 附件 / 工具标记确认 | `attachment_store` `tool_markup` | 聊天 |

### 1.2 支线 / 半成品 / 外来件（本计划处理对象）

| # | 功能 | 位置 | 现有消费者 | 现状 | 处置（按 §0.2） |
|---|------|------|-----------|------|----------------|
| S1 | 探索线：漫游 / 扩散 / 睡眠桥 / 网络图 | `wander/*` `core/sleep.py` `routers/network.py` `routers/maintenance.py(/api/sleep*)` | 前端 Network 页 + Config→测试台（`/api/network` `/api/wander` `/api/spread` `/api/wander/spread` `/api/spread/wander` `/api/sleep` `/api/sleep/bridges`）；`memory_service` | 可用；`TopicMixer.get_wander_candidates` 因 `min_idle_days` 对 `updated` 判定，当前恒为空 | **支线保留**（D8）→ H4 |
| S2 | 主观时间 / 会话模式 | `subjective_time.py` `routers/session.py` | `DecayManager`、MCP `tick`、`/api/session` `/api/tick`（前端 Config 页） | 可用，体量小 | **支线保留**，无动作 |
| S3 | 项目模式 / 文件沙盒（探索-8） | `project_store` `file_workspace` `version_log` `reindex` `routers/projects.py`；MCP `file_list/read/write/mkdir/restore`；`chat_engine` 项目模式注入 `version_log` | 前端 `/api/projects`；MCP | 可用；无总闸 | **支线保留 + 总闸**（D4）→ H3 |
| S4 | 实验框架 | `agent_experiment.py` `experiment_runner.py` `routers/experiments.py` `experiments/_template.md` | 仅 REST `/api/experiments*`，**前端 0 调用** | 无人用 | **退役**（D3）→ H2 |
| S5 | LLM 参与检索 | `query_expansion.py` `concept_expand.py` `llm_rerank.py`；YAML `retrieval.{query_expansion,llm_rerank,concept_expand}`（≈L149–170） | `card_surfacing.search_cards_hybrid` `memory_service` `routers/emerge.py` `deps.py` | 全关 | **留 1 退 2**（D5）→ H3 |
| S6 | 人格校准线 | `persona_analyzer` `persona_calibration`(82KB) `persona_blocks` `persona_modules` `persona_sample_parser`；`routers/vault.py` style-profile 4 端点 + `/api/persona/sample-preview`；前端 `PersonaCalibrationLab` | `import_conversation._maybe_attach_style_profile`、`topic_mode.get_group_style_profile`、`memory_vault_helpers` | 可用；`persona:` 段在 YAML L144，但闸是否管到 `topic_mode` 读取 **待确认** | **支线保留 + 一闸到底**（D6）→ H5 |
| S7 | 认知轨 | `ember_store.py` `stores/event_store.py` `stores/impression_store.py` `stores/schema.sql`；`stores/cognitive/cognitive.db` | `chat_engine`（每轮 `save_event` + impression 情绪均值）、`routers/emerge.py`（`search_events` / `impressions`）、`routers/memories.py` `routers/vault.py`（`save_event`）、`DecayManager._apply_user_decay_prefs`、`import_batch` | 可用；无总闸；与卡轨双写同一对话 | **支线保留 + 总闸**（D7）→ H5 |
| S8 | 前端冲突确认 | `ConflictConfirmPanel.tsx`、`MemoryHubPage` sidebar `kind:'conflict'`、`api.ts` 的 `/api/conflicts/report` `/api/facts/confirm`、`ChatPage` 触发处 | **后端无对应路由** | 半成品，点了必 404 | **退役前端**（D2）→ H2 |
| S9 | `desktop-widget/` | Electron 壳，`GUI_URL = http://127.0.0.1:3080`（DeepSeek Harness） | 无 | 外来件 | **搬出 Ember**（D1）→ H2 |
| S10 | 无前端消费者的 REST | `/api/recall` `/api/contextualize` `/api/live-slice` `/api/integrity` `/api/maintenance/reset-chains` `/api/memories/purge` `/api/cards/search` `/api/associations` `/api/memory-match/settings`（前端有调）`/api/experiments*` | 评测脚本 / MCP / 运维 | 合法但需标注 | H6 只做**标注**（docstring 写「运维/脚本用」），除 `/api/experiments*` 外不删 |
| S11 | 设计稿：因果链 relations | `docs/history/EXECUTION_PLAN_CAUSAL_CHAIN.md` | — | 未动代码 | **搬 `docs/plans/`**（D9）→ H6 |
| S12 | `decision` 事件类型 | `stores/schema.sql` `event_store.py` | 认知轨内部 | 只是事件枚举值，非旧桶「决策记忆」 | 无动作（已随旧桶退役闭环） |
| S13 | `fact_threads` / `working_memory`（#40/#41） | 代码中 **0 引用**（仅 `core/buckets/derived/` 有历史产物） | — | 不在本分支 | 无动作；`CHORE_LIST` 若有条目改为「仅 main 分支」 |

---

## 2. 工单

### H1 — 复核与拍板（半天内）

1. 维护者在 §0.2 勾选 D1–D9。
2. 执行者对 §1.2 每一行跑一次 `rg -l`，把结果贴进 `COMPLETION_CHECKLIST_H1.md`；与表中「现有消费者」不一致处**先改表再动手**。
3. 特别确认两处：
   - `chat_engine.py` 里对 `file_workspace / agent_experiment / experiment_runner / project_store` 分别是**哪个**在用（决定 H2 能删什么）。
   - `persona.enabled`（YAML L144 段）目前被哪些文件读取：`rg -n "persona.*enabled|get_group_style_profile|attach_style_profile"`。

**验收**：清单里每行都有 rg 证据；无代码改动，可不 commit。

### H2 — 退役外来件与半成品（D1 / D2 / D3）

| 项 | 处置 |
|----|------|
| `desktop-widget/` | `git mv desktop-widget ../desktop-widget`（父仓根）；父仓 `.gitignore` 若有 `Ember/desktop-widget/**` 规则同步改；Ember 的 `DEV_PORTS.md` / README 若提到 3080 端口删掉 |
| 冲突确认前端 | 删 `ConflictConfirmPanel.tsx`；`MemoryHubPage.tsx` 去掉 `kind:'conflict'` 分支与 `onCardSelect`；`App.tsx` 去 `chatConflicts / chatSessionId` state 及 `ConflictReportEntry` import；`api.ts` 删 `conflictsReport` / `factsConfirm` 及 `ConflictReport*` 类型；`ChatPage.tsx` 去触发点；locales 删对应 key。**若 `chat_engine` 有产生 conflict 报告的后端逻辑**（`rg -n "conflict" core/chat_engine.py core/tool_markup.py`）：只删「发给前端」的输出字段，不删检测逻辑，并在 `CHORE_LIST` 记「冲突确认 UI 待重做（后端路由缺失）」 |
| 实验框架 | `git rm core/agent_experiment.py core/experiment_runner.py routers/experiments.py`，删 `experiments/` 目录；`api.py` 去 `experiments.router` 注册与 import；`routers/__init__.py` 去 import；`chat_engine.py` / `server.py` 若引用 `agent_experiment`（H1 确认）→ 删该工具分派。`file_workspace` `project_store` `version_log` `reindex` **不动** |

**验收**
- `rg -n "desktop-widget|3080" --glob '!docs/history/**' .` → 0
- `rg -n "conflicts/report|facts/confirm|ConflictConfirm|ConflictReport" frontend/src` → 0
- `rg -n "agent_experiment|experiment_runner|/api/experiments" --glob '!docs/**' --glob '!test/_scratch/**' .` → 0
- `npm run build` 0 error；护栏全绿。

### H3 — 支线总闸与 LLM 检索开关收敛（D4 / D5）

**项目模式总闸**
1. YAML 新增段：
   ```yaml
   projects:
     enabled: true          # 项目模式 / 文件沙盒 / MCP file_* 工具
   ```
2. `routers/deps.py`：读 `config["projects"]["enabled"]`，为 `False` 时 `api.py` 不注册 `projects.router`，`server.py` 不注册 `file_*` 5 个工具，`chat_engine` 项目模式注入 `version_log` 的分支跳过。
3. 前端 `/api/projects` 请求失败（404）时 Import/Config 页项目选择器隐藏而非报错（**只加 guard，不改布局**）。

**LLM 检索开关**
1. `git rm core/concept_expand.py core/llm_rerank.py`；`card_surfacing.search_cards_hybrid` / `memory_service` / `routers/emerge.py` / `deps.py` 去对应分支与 import；YAML 删 `retrieval.concept_expand` `retrieval.llm_rerank` 段。
2. `retrieval.query_expansion` 保留，确认唯一闸是 `retrieval.query_expansion.enabled`（默认 `false`）。
3. `RETRIEVAL_OVERVIEW.md` 把 rerank / concept_expand 结论改成「已退役，结论见 docs/history」。

**验收**
- `rg -n "concept_expand|llm_rerank|ListwiseReranker" --glob '!docs/**' --glob '!test/_scratch/**' .` → 0
- `projects.enabled: false` 起 `api.py`：`GET /api/projects` 404，其他页面正常；`server.py` 工具列表无 `file_*`
- recall eval = 基线（三开关本来全关，数值必须一位不差）

### H4 — 探索线整理（D8）

| 项 | 处置 |
|----|------|
| wander 候选恒为空 | `wander/topic_mixer.py::_get_candidates_new` 的 idle 判定改为 `days_idle = _days_since(card.get("last_active") or card.get("created"))`（不再看 `updated`；A6 已让衰减不刷 `updated`，但导入/标注仍会刷）。`min_idle_days` 语义在 YAML 注释写清「按创建/最近命中」 |
| 总闸 | 确认 `wander.enabled` / `sleep.enabled` / `spreading_activation.enabled` 三个闸都存在且各管一件事；`spreading_activation.enabled: false` 时 `/api/spread*` 返回 `{"mode":"disabled"}` 而非 500 |
| MCP ↔ REST 对齐 | `server.py` 若有 `wander` / `sleep` 工具（H1 用 `rg "@mcp.tool" -A2` 确认；目前看只有 emerge/hold/grow/trace/pulse/recall/tick/file_*）→ 没有就不加，记入功能矩阵「仅 REST」 |
| Config→测试台 | `TestPage.tsx` 里 wander / sleep / spread 按钮保留；闸关时按钮禁用并显示原因（用现有 `test-meta` 样式，不加新组件） |

**验收**
- 进程内：`await topic_mixer.get_wander_candidates()` 在 214 张卡上 > 0
- `POST /api/wander` `/api/sleep` `/api/spread` 200；闸关时 200 + `disabled`
- recall eval = 基线

### H5 — 人格线与认知轨一闸到底（D6 / D7）

**人格线**
1. YAML `persona.enabled`（已有段）为唯一总闸。为 `false` 时：`routers/vault.py` 4 个 style-profile 端点 + `/api/persona/sample-preview` 返回 400 `persona disabled`；`import_conversation._maybe_attach_style_profile` 直接 return；`topic_mode.get_group_style_profile` 返回 `None`。
2. 前端 `PersonaCalibrationLab` 入口：闸关时隐藏（读 `/api/config` 或首个请求 400 即隐藏，二选一，**不新增端点**）。

**认知轨**
1. YAML 新增：
   ```yaml
   cognitive:
     enabled: true          # cognitive.db 事件日志 + 用户印象；关闭后 emerge 无事件通道、衰减无用户偏好
   ```
2. `deps.py`：`enabled: false` 时 `ember_store = None`，`impression_store = None`；所有消费者已是 `if self.impression_store:` / `if ember_store:` 风格 → 逐个确认（`chat_engine` L1686/L2059、`routers/emerge.py` L55/L277、`routers/memories.py` L417、`routers/vault.py` L526、`import_batch`、`DecayManager`）。
3. `docs/` 新增一页 `docs/COGNITIVE_TRACK.md`（≤40 行）：写清它存什么、谁读、和卡轨的重叠（同一对话双写），以及「后续合并方向」——这是 D7 里唯一的文档产出，不实施合并。

**验收**
- `persona.enabled: false` / `cognitive.enabled: false` 分别起 `api.py`：健康 200、聊天一轮正常、`/api/emerge` 200；日志无 Traceback
- 默认（都 `true`）下 recall eval = 基线

### H6 — 标注、搬迁与收尾

1. S10 列表里的 REST（`/api/experiments*` 已在 H2 删）在各 router 函数 docstring 首行加 `[ops]` 或 `[eval]` 标签；`DEV_PORTS.md` 或 `docs/API_SURFACE.md`（新建，一页）列出「前端在用 / 仅 MCP / 仅脚本」三栏——这张表直接复用到 README。
2. `git mv docs/history/EXECUTION_PLAN_CAUSAL_CHAIN.md docs/plans/`（D9）。
3. `CHORE_LIST.md`：删「fact_threads / working_memory」若有；加「冲突确认 UI 待重做（后端路由缺失）」「认知轨与卡轨合并（见 docs/COGNITIVE_TRACK.md）」。
4. 本文件 → `docs/history/EXECUTION_PLAN_BRANCH_FEATURES.md`；`docs/history/branch_checklists/` 收齐 H1–H6 清单。

**验收**：根目录 `.md` 仍只剩 `RETRIEVAL_OVERVIEW / CHORE_LIST / DEV_PORTS`；护栏全绿；`git status` clean。

---

## 3. 交付物（写文案要用）

完成后应存在的四样东西，README / 产品介绍以它们为事实来源：

1. **功能矩阵**：§1 表（更新为终态），落到 `docs/API_SURFACE.md`。
2. **开关清单**：`chains / embedding / persona / cognitive / projects / wander / sleep / spreading_activation / retrieval.query_expansion / snapshot / version_log / lab_store` 各自的 `enabled` 与默认值（从终态 YAML 抄）。
3. **数据面清单**：`core/buckets/{cards,chains,labels,groups,derived,projects}`、`ember_embeddings.db`、`stores/cognitive/cognitive.db`、`.integrity_log.jsonl`、`.conversations.json` 各自谁写谁读。
4. **入口清单**：REST（前端在用 / 仅 MCP / 仅脚本）、MCP 工具（`emerge hold grow trace pulse recall tick [file_*]`）、聊天工具（`emerge hold trace grow`）、聊天命令（`/query`、`@ref`）。

---

## 附录 — 风险与回滚

| 风险 | 缓解 |
|------|------|
| H2 删冲突 UI 时误删 `chat_engine` 里的冲突**检测**逻辑 | 只删输出到前端的字段；检测逻辑保留并在 CHORE 记账 |
| H3 项目总闸让 MCP 客户端丢 `file_*` 工具 | 默认 `true`；README 写明 |
| H4 改 idle 语义后 wander 候选突然变多，Network 页 / 测试台行为变化 | 属预期修复；recall 不受影响（wander 不参与浮现打分） |
| H5 认知轨关闭后 `DecayManager` 用户偏好失效 | 只影响 `impression_store` 存在时的可选倍率；默认闸开 |
| 任一工单 recall 偏离基线 > 0.5pt | 立即 `git reset --hard branch-H<x-1>-<日期>`，定位后再来 |
