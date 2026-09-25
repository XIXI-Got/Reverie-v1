# EXECUTION_PLAN_PROJECT_CLEANUP — 项目梳理 / 旧桶轨退役

> 目标：把 Ember 收敛成「单一数据轨（卡片轨 v3）+ 认知轨」的干净结构，删掉旧桶轨全部代码、数据、配置与测试残留，为后续把 `Ember/` 独立成仓做准备。
> 本计划是可分发工单：每个工单独立可交给一个人 / 一个 agent 执行，内含 文件清单 · 步骤 · 禁止事项 · 验收 · 回滚。

---

## 0. 阅读须知

### 0.1 已拍板的决策（执行者不得改）

| # | 决策 | 含义 |
|---|------|------|
| D1 | `temp/fix-zero-hit` 是当前工作主体 | 所有工单都在这条分支（或从它切出的 `chore/cleanup-*`）上做；**不要**拿 `main` 做对照修代码，`main` 的 27 个独有提交在 Ember 独立成仓时再处理 |
| D2 | 旧桶轨**彻底退役** | 不保留兼容开关、不保留「桶→卡片」运行时投影；`bucket_manager.py`、`decay_engine.py` 等最终**删除**而非停用 |
| D3 | 父目录 `Reverie-v1/` **保留不动** | 不移动、不删除父目录任何文件；但要**切断 Ember 对父目录的运行时/测试依赖**（见工单 E） |
| D4 | 评测集问题（QA fact 去重等）**延后** | 不改 `test/qa*.json`、`corpus/`、`marks/` 的内容，不调检索参数 |
| D5 | 不做检索/浮现的行为优化 | 本计划的一切改动都以「回归指标不变」为验收，不追求提升 |

### 0.2 术语

| 术语 | 指代 | 代码位置 |
|------|------|----------|
| 旧桶轨 | `.md` frontmatter 记忆桶（valence/arousal/domain/digested/resolved）、`embeddings.db`、`bucket_meta.db`、Ebbinghaus 桶衰减、桶去重、桶 ingest | `core/bucket_manager.py` `core/decay_engine.py` `core/dedup_engine.py` `core/ingest_engine.py` `core/embedding_engine.py` `core/bucket_meta_index.py` `core/name_writeback.py` `core/memory_query.py` `core/ref_resolver.py` `core/demo_seed.py` |
| 卡片轨 | `buckets/cards/*.json` 记忆卡 + 标签索引 + 链 + 主题索引 + 记忆组；`ember_embeddings.db`；`DecayManager` | `stores/card_store.py` `stores/chain_store.py` `stores/topic_index.py` `stores/memory_group_store.py` `stores/decay_manager.py` `ember_embedding.py` `core/card_surfacing.py` `core/chain_surfacing.py` |
| 认知轨 | 事件/印象/画像 FTS5 | `ember_store.py` `stores/cognitive/` |
| 浮现枢纽 | 全系统统一入口 `search_for_surfacing(...)`，目前**挂在 `BucketManager` 上**（`core/bucket_manager.py` ≈ L1074），实际逻辑走 `ChainSurfacing → CardSurfacing.surface_with_policy` | 工单 A1 把它抽出来 |

### 0.3 环境与护栏命令（所有工单共用）

```powershell
cd F:\AI_Sandbox\Reverie-v1\Ember
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8   # 中文文件名/输出

# 护栏 1：黄金回归（13 例，隔离数据目录 test/data-golden-cards；A5 起全部卡片轨）
python test/golden_regression.py

# 护栏 2：召回评测（隔离 store，不碰 core/buckets）
python test/run_ember_recall_eval.py --k 1,3,5,10,20 --out-name cleanup_<工单号>

# 护栏 3：服务能起
python api.py          # 另开终端： curl http://127.0.0.1:1315/api/health  → 200
python server.py       # MCP 能起，无 import 报错即可 Ctrl+C

# 护栏 4：前端能编
cd frontend; npm run build; cd ..
```

基线数值由工单 0 落盘到 `test/output/cleanup_baseline/`，后续所有工单以它为准。

### 0.4 通用规则

1. **一个工单一个（或一组）commit**，commit message 前缀 `cleanup(<工单号>): ...`。不 push，不合并到 `main`。
2. **路径遮蔽规则**（沿用现有约定）：`sys.path` 顺序 `routers > wander > stores > core`，新建模块名不得与任何一层的既有文件同名。
3. **删代码前先 grep**：每个被删模块，先 `rg -n "from <mod> import|import <mod>" --glob '!test/**'` 确认 0 消费者，再删文件。
4. **不动 `core/buckets/` 里的卡片/链/标签/组数据**，除工单 C 明确列出的项。
5. **不动 `test/qa*.json` / `test/corpus/` / `test/marks/`**（D4）。
6. 遇到「这个函数看起来卡片轨也在用」的情况：**保留并在工单里记一条备注**，不要顺手重写。

---

## 1. 工单总览与依赖

```
工单 0 护栏与基线 ──┬─► 工单 A 旧桶轨退役·后端 ──► 工单 B 前端 & /api/memories 形状 ──┐
                    │        (A1→A2→A3→A4→A5→A6 顺序)                                   │
                    ├─► 工单 C 数据目录清理（A5 完成后执行）                               ├─► 工单 G breath→emerge 命名统一（最后）
                    ├─► 工单 D 配置收敛（A5 完成后执行）                                   │
                    ├─► 工单 E test/ 分层 & 脱离父目录（可与 A 并行，E3 需 A5 后）           │
                    └─► 工单 F 文档归档（任何时候，可并行）───────────────────────────────┘
```

| 工单 | 名称 | 规模 | 前置 | 可并行 |
|------|------|------|------|--------|
| 0 | 护栏与基线 | 小 | — | — |
| A | 旧桶轨退役 · 后端（A1–A6） | **大** | 0 | 内部串行 |
| B | 前端 & `/api/memories` 家族改读卡片 | 中 | A3 | 与 C/D/E/F 并行 |
| C | 数据目录清理 | 小 | A5 | 与 B/D/E/F 并行 |
| D | `config.ember.yaml` 收敛 | 中 | A5 | 与 B/C/E/F 并行 |
| E | `test/` 分层 & 脱离父目录依赖 | 中 | 0（E3 需 A5） | 与 A 并行 |
| F | 根目录文档归档 | 小 | — | 随时 |
| G | `breath → emerge` 命名统一 | 中 | A, B | 最后 |

---

## 2. 通用验收（每个工单结束都跑）

| 项 | 期望 |
|----|------|
| `python test/golden_regression.py` | `card_match` 方法通过数 = 工单 0 记录的基线（预期 13/13） |
| `python test/run_ember_recall_eval.py --k 1,3,5,10,20 --out-name cleanup_<工单>` | `combined@3` / `combined@20` 与基线差 ≤ 0.5pt（基线约 60.8% / 86.7%）；L1 slice coverage 105/105 |
| `python api.py` + `GET /api/health` | 200；启动日志无 `Traceback` |
| `python server.py` | 能起，无 import 报错 |
| `cd frontend && npm run build` | 0 error（工单 B/G 必跑，其余工单若没动前端可跳过） |
| `rg` 断言 | 见各工单「验收」与附录 B |

---

## 工单 0 — 护栏与基线

**目标**：把当前状态钉住，后续所有工单都对着它比。

### 文件
- 新建 `test/output/cleanup_baseline/`（目录）
- 新建 `test/output/cleanup_baseline/BASELINE.md`

### 步骤
1. `git tag cleanup-baseline-$(Get-Date -Format yyyyMMdd)`（只打 tag，不 commit 任何东西；工作区现有改动按 D1 视为已备份）。
2. 跑 `python test/golden_regression.py`，**分别记录**三种方法（`bucket_search` / `active_query` / `card_match`）各自的通过数。退役后只剩 `card_match`，所以 `card_match` 单独的数字才是后续基线。
3. 跑 `python test/run_ember_recall_eval.py --k 1,3,5,10,20 --out-name cleanup_baseline`，把 `combined@1/3/5/10/20`、text/vector 分列、L1 coverage 抄进 `BASELINE.md`。
4. 起 `python api.py`，`GET /api/health`、`GET /api/status`、`GET /api/memories?limit=5`、`GET /api/cards?limit=5`、`GET /api/network`，把返回 JSON 的**顶层字段名**抄进 `BASELINE.md`（工单 B 要保形状）。
5. 记录数据目录现状：`core/buckets/` 下 `cards/*.json` 数、`chains/` 数、`labels/` 数、`groups/` 数、`dynamic/*.md` 数、`archive/*.md` 数、各 `.db` 大小。
6. `cd frontend && npm run build` 确认当前能编。

### 验收
- `BASELINE.md` 存在且包含上述 5 组数字。
- `git tag -l cleanup-baseline-*` 有输出。

### 禁止
- 不修任何代码；不动数据。

---

## 工单 A — 旧桶轨退役 · 后端

> 大工单，**必须按 A1→A6 顺序**。每个子工单结束跑一次通用验收。
> 判定原则：一个函数/分支只要以 `bucket_mgr` 的桶为数据对象、或读桶专有字段（`valence/arousal/domain/digested/resolved/bucket_type/wikilink`），就属于旧桶轨。

### A1 — 抽离浮现枢纽 `search_for_surfacing`

**目的**：让 `chat_engine` / `memory_service` / `routers/breath.py` 不再通过 `BucketManager` 访问浮现，为 A5 删 `bucket_manager.py` 扫清路径。

**文件**
- 新建 `core/surfacing_hub.py`
- `core/bucket_manager.py`（`search_for_surfacing` ≈ L1074–1110，只读不改，A5 时整文件删）
- `core/chain_surfacing.py`（`ChainSurfacing.surfacing_search(self, bucket_mgr, ...)` 签名）
- `core/chat_engine.py`（`_memory_context` 内 `self.bucket_mgr.search_for_surfacing(` ≈ L1336；`self.bucket_mgr.touch(` ≈ L1422）
- `core/memory_service.py`（`_breath_chat_data` ≈ L495–600 内 `self.bucket_mgr.search_for_surfacing(` ≈ L506）
- `routers/breath.py`（`/api/breath` 走 surfacing 模式处；`/api/breath-debug` L324 起）
- `routers/deps.py`（注入）

**步骤**
1. 新建 `core/surfacing_hub.py`，提供
   ```python
   class SurfacingHub:
       def __init__(self, config, *, card_store, chain_store=None, topic_index=None): ...
       async def search(self, query: str, *, limit: int, project_id: str = "", config: dict | None = None) -> list[dict]: ...
   ```
   逻辑 = 现 `BucketManager.search_for_surfacing` 去掉两段：
   - `project_id` 分支原本走 `ref_resolver.surfacing_search_with_refs`（桶向量/hybrid）→ 改为把 `project_id` 直接传给 `ChainSurfacing.surfacing_search`；若 `CardSurfacing.surface_with_policy` 尚无 `project_id` 过滤，**补一个按 `card["project_id"]` 的前置过滤**，不改打分。
   - 末尾「refs / vector 兜底」段（桶向量）→ 删除。卡片轨已有 `search_cards_hybrid` 作为向量补充，本工单不新增兜底。
2. `ChainSurfacing.surfacing_search` 去掉 `bucket_mgr` 形参（内部凡 `bucket_mgr.` 引用逐个确认：若只是取桶做回退 → 删；若是取卡片 → 换 `self.card_sf` / `card_store`）。
3. `routers/deps.py` 构造 `surfacing_hub = SurfacingHub(config, card_store=card_store, chain_store=..., topic_index=...)`，注入 `ChatEngine`、`MemoryService`、`routers/breath.py`。
4. 三处调用改成 `await surfacing_hub.search(q, limit=..., project_id=..., config=surf_config)`。**返回条目结构必须和原来一致**（`_memory_context` 之后的过滤/分数地板/注入头都依赖这些键）。
5. `chat_engine` 里 `self.bucket_mgr.touch(touch_id)` → **删除**（卡片无 touch 语义；若未来要激活计数，另开需求）。

**禁止**
- 不改 `CardSurfacing` 打分、不改 10 级策略、不改 `surfacing.*` 任何默认值。

**验收**
- `rg -n "search_for_surfacing" --glob '!test/**'` 只剩 `core/bucket_manager.py` 内的定义（A5 删）。
- 通用验收全绿；`recall eval` 差 ≤ 0.5pt。

### A2 — `memory_service.py` 死路径清除 + `trace` 卡片化

**文件**：`core/memory_service.py`（当前 ≈ 2250 行）

**要删的（按函数）**

| 函数 / 段 | 位置（约） | 说明 |
|-----------|-----------|------|
| `hold_with_merge` | L160–288 | 桶合并写入 |
| `breath_data` 内 `card_store is None` 之后的 5 个分派 | L342–406 | 分派本体保留：`for_chat → _breath_chat_data`，否则 `_emerge_card_data`；删掉对 `_breath_importance/_breath_project_replay/_breath_surfacing/_breath_feel/_breath_query` 的分派 |
| `_breath_importance` `_breath_project_replay` `_breath_surfacing` `_breath_feel` `_breath_query` `_domain_to_category` 及其 helper | L602–1143 | 整段删 |
| `hold_data` 内 `if self.card_store is not None: return await self._hold_card(...)` **之后**的全部桶写入 | L1367–1512 | 保留 `_hold_card` 分派；把 `if self.card_store is not None` 判断去掉，直接调 `_hold_card` |
| `grow_data` 中 `card_store is None` 的桶分支 | L1649 之后 | 同上处理 |
| `recall_data` 中 `card_store is None` 的桶分支 | L1823 之后 | 同上 |
| `pulse_data` 中读 `bucket_mgr` 统计的部分 | L1766–1820 | 改读 `card_store.list_ids()` 数量、`chain_store` 数量、`DecayManager` 状态 |
| `spread_data` / `wander_data` 中传 `self.bucket_mgr, self.embedding_engine` | L2005–2118 | 见 A5 中 `spreading_activation` / `topic_mixer` 改签名后同步 |
| 构造函数中 `bucket_mgr / dehydrator(桶用法) / embedding_engine / decay_engine / dedup_engine` 形参 | L120–160 | `decay_engine`、`dedup_engine`、`embedding_engine`、`bucket_mgr` 删；`dehydrator` 保留（见 A5 dehydrator 说明） |

**`trace_data` 卡片化**（L1527–1640 现为纯桶实现）
- MCP `trace` 目前「暂停」，聊天工具列表里仍有 `trace`（L47–109 schema）。执行者二选一，**默认选 (a)**：
  - (a) 重写为 `_trace_card`：支持 `card_id` + `importance / pinned / content / delete`；`delete → card_store.delete(card_id)`（尊重 `MemoryImmutableError`）；其余走 `card = card_store.get(id); 改字段; card_store.save(card)`。删除 `valence/arousal/domain/resolved/digested/ref` 参数。
  - (b) 从聊天工具 schema 与 `server.py` 中移除 `trace`。
- `format_trace_chat_text`（`core/tool_formatters.py` L215）同步字段。

**验收**
- `rg -n "bucket_mgr|decay_engine|dedup_engine|embedding_engine|hold_with_merge|_breath_importance|_breath_project_replay|_breath_surfacing|_breath_feel|_breath_query" core/memory_service.py` → 0。
- 聊天里调用 `hold` / `breath`（模型工具）仍能写卡、读卡；`trace` 按选项 (a)/(b) 之一行为正确。
- 通用验收全绿。

### A3 — routers 旧桶端点：改读卡片或删除

**文件**：`routers/memories.py` `routers/breath.py` `routers/ingest.py` `routers/demo.py` `routers/network.py` `routers/maintenance.py` `routers/lab.py` `api.py`（router 注册 & `_AUTH_EXEMPT_ALWAYS`）

| 端点 | 现状 | 处置 |
|------|------|------|
| `GET /api/memories` | 桶分页 + `load_chain_memory_buckets` 伪桶投影 + `decay_engine.calculate_score` | **保留路径与返回形状**，数据源换 `card_store.list_all()`，排序用 `card.get("score", 1.0)`（DecayManager 已写）。字段映射见工单 B 表 |
| `GET /api/memories/{id}` | 桶详情 | 同上，读 `card_store.get`；找不到再查 `chain_store` 节点（原伪桶行为） |
| `POST /api/memories` | `dehydrator.analyze` + `bucket_mgr.create` | 改调 `memory_service.hold_data(...)`（已是卡片） |
| `DELETE /api/memories/{id}` | 桶删 + `embedding_engine.delete_embedding` | `card_store.delete` + `ember_embedding` 对应删除 |
| `POST /api/memories/{id}/immutable` | 桶 | 卡片已有 immutable 语义（`MemoryImmutableError`），改读写卡 |
| `POST /api/memories/purge` | 桶 | 改为调用 `routers/lab.py` 的 wipe 逻辑（卡 + 链 + 标签 + 组），或直接删除此端点并让前端调 `/api/lab/wipe`（前端有引用则保留） |
| `POST /api/trace` | 桶 | 跟 A2 的 `trace` 决定：(a) 转卡；(b) 删 |
| `POST /api/memories/{id}/feedback` | 桶 feedback | 前端若无引用 → 删；有引用 → 改为写 `card["feedback"]` 字段（不参与打分，D5） |
| `GET /api/recall` | `decay_engine.calculate_score` | 改调 `memory_service.recall_data()`（A2 后已是卡） |
| `GET /api/cards/search` | 已是卡 | 不动 |
| `POST /api/contextualize` | `chunking.contextual` 实验 | 与 `dehydrator.run_contextualizer` 一起**保留**（LLM 实验端点，不是桶） |
| `POST /api/breath` 各 `mode` | `importance/project_replay/surfacing/feel/query` 分派到 A2 删掉的函数 | 只保留 `for_chat` 与默认 `emerge` 两条；其余 mode 返回 400 `{"error":"mode retired"}` |
| `GET/POST /api/query` `GET /api/breath-debug` | 桶打分调试（`_calc_topic_score` 等） | **删除**端点与 helper |
| `routers/ingest.py` 全部 | 桶 ingest | **删除文件**；`api.py` 去注册 |
| `routers/demo.py` 全部 | `demo_seed` 桶种子 | **删除文件**；`api.py` 去注册（前端若有「一键演示」按钮，工单 B 一并移除） |
| `GET /api/network` | 已有卡片分支（`has_cards → build_cognitive_network_graph`，L35–39），后面是 `bucket_mgr.list_all + build_network_graph` 桶回退（L46–53） | 删桶回退分支，只留卡片分支；返回形状保持 |
| `POST /api/dedup` (`maintenance.py`) | 桶去重 | **删除**端点 |
| `GET /api/integrity` | 桶+卡+链绑定 | 保留，A5 去桶绑定 |

**验收**
- `rg -n "bucket_mgr|decay_engine|dedup_engine|embedding_engine|ingest_engine|demo_seed|load_chain_memory_buckets" routers/` → 0。
- 工单 0 记录的 `/api/memories` `/api/memories/{id}` `/api/network` 顶层字段名不变。
- `_AUTH_EXEMPT_ALWAYS` 仍包含 `/api/memories` `/api/breath` `/api/cards/search`（前端匿名读用）。

### A4 — `server.py`（MCP）旧 hooks

**文件**：`server.py`

| 段 | 位置（约） | 处置 |
|----|-----------|------|
| `breath-hook` 自定义路由 | L298–358 | 用 `dehydrator.dehydrate` 给桶做摘要 + `decay_engine.calculate_score` → 改为调 `memory_service.breath_data(...)`（卡）；或直接删除该 route（确认无外部客户端后） |
| `dream-hook` | L365–401 | 同上 |
| `/ingest` route | L418–443 | **删除** |
| `/health` 里的桶统计 | L284 附近 | 改读 `card_store.list_ids()` 数 |
| `pulse` 工具中 `decay_engine` 引用 | L575 附近 | 改读 `card_decay`（DecayManager）状态 |
| 顶部 import & 构造 | — | 去掉 `decay_engine / dedup_engine / embedding_engine / bucket_mgr` |

**验收**：`rg -n "bucket_mgr|decay_engine|dedup_engine|embedding_engine|ingest" server.py` → 0；`python server.py` 能起。

### A5 — 删除旧桶引擎 & 清理横切模块

**前置**：A1–A4 完成，且下列每个模块 `rg` 确认消费者为 0（`--glob '!test/**'`；测试侧在工单 E 处理）。

**直接删除的文件**

| 文件 | 备注 |
|------|------|
| `core/bucket_manager.py` | 浮现枢纽已在 A1 抽走 |
| `core/decay_engine.py` | 桶衰减；卡片衰减由 `stores/decay_manager.py` 承担（见附录 A） |
| `core/dedup_engine.py` | 桶去重 |
| `core/ingest_engine.py` | 桶 ingest |
| `core/embedding_engine.py` | 旧向量库 `embeddings.db`；卡片轨用 `ember_embedding.py` |
| `core/bucket_meta_index.py` | `bucket_meta.db` |
| `core/name_writeback.py` | 桶名回写 |
| `core/memory_query.py` | `active_memory_query` 模糊桶查（`chat_engine` ≈ L2013 的 fallback 一起删） |
| `core/ref_resolver.py` | 桶 ref 解析 + 桶向量兜底（A1 已不依赖） |
| `core/demo_seed.py` | 桶演示种子 |

**改造（去桶分支，保卡片分支）的文件**

| 文件 | 改什么 |
|------|--------|
| `core/dehydrator.py` | **保留文件**。它是 LLM 客户端持有者（`persona_calibration.py` L677、`persona_analyzer.py` L239 用 `dehydrator.client/model`；`routers/memories.py` 用 `run_contextualizer`）。删掉只服务桶的方法：`dehydrate(content, metadata)`（桶摘要）、`merge`（桶合并）。`analyze` / `digest` 若 `_hold_card` / `_grow_card` 仍在用则保留，否则删。文件头注释同步。 |
| `core/integrity.py` | 去掉 `bucket_mgr` 绑定（≈ L267/336/391），只校验 cards / chains / labels / groups |
| `core/sleep.py` | `SleepEngine.__init__` 去 `embedding_engine`；`append_relations` 等处的桶分支（≈ L263–345）删，保留 `card["score"]`/卡片关系部分 |
| `wander/topic_mixer.py` | 去 `embedding_engine`（≈ L72/229–233/391–424/520/608/642 的 `use_old` 桶向量路径），只保留 `ember_embedding` 路径 |
| `wander/spreading_activation.py` | 去 `bucket_mgr / embedding_engine` 形参与桶分支（≈ L371–436），只保留卡片激活；`memory_service.spread_data` 同步改签名 |
| `wander/network_graph.py` | 删 `load_chain_memory_buckets`（≈ L214–239）与 `build_network_graph`（桶图，≈ L278–334）；保留 `build_cognitive_network_graph` |
| `core/reindex.py` | `execute_reindex` 去 `bucket_mgr / embedding_engine` 形参（`chat_engine` 三处调用 ≈ L1781/2168/2687 同步） |
| `core/chat_engine.py` | 构造函数去 `bucket_mgr / embedding_engine / dehydrator(若仅桶用)`；删 `active_memory_query` fallback（≈ L2011–2020）；`_memory_context` 已在 A1 改完 |
| `core/utils.py` | `load_config` 中创建 `permanent/dynamic/archive` 目录的三行（≈ L554–556）删；`SimpleBM25 / fuse_scores / compute_retrieval_scores / is_news_domain / within_max_idle_days` 等桶打分 helper：grep 0 消费者则删；文件头「被谁依赖」注释同步 |
| `routers/deps.py` | 删 `BucketManager / DecayEngine / DedupEngine / EmbeddingEngine / IngestEngine / BucketMetaIndex` 构造（≈ L243–303）与 `_embed_bucket_after_create`（≈ L343）；`_patch_config → apply_decay_hot_reload(...)` 去 `decay_engine=` 形参 |
| `core/decay_reload.py` | `apply_decay_hot_reload` 去 `decay_engine` 形参，只对 `card_decay.reload_params` |
| `api.py` | lifespan 去 `decay_engine.ensure_started()`（≈ L134）、dedup 启动（≈ L144）、`embedding_engine.ensure_write_worker_started/stop_write_workers`（≈ L150/183） |
| `ember_types.py` | 若有 `BucketMeta`-类 TypedDict 且无消费者 → 删 |

**验收**
- 附录 B 的全部 `rg` 断言为 0（`--glob '!test/**'`）。
- `python -c "import api"`、`python -c "import server"` 无报错。
- 通用验收全绿。

### A6 — `DecayManager` 补齐（把桶衰减仅存的有用语义搬过来）

**背景**：见附录 A。两件事是 `DecayEngine` 有、`DecayManager` 没有，且当前配置/预设**还在写**：

1. `decay.adaptive.domain_multipliers`（键已经是卡片类别名 `个人记忆/技术记忆/...`）与场景预设里的 `decay.domain_multipliers`（`core/context_budget.py` ≈ L508–513）—— **只有 `DecayEngine` 读**，对卡片目前是空操作。
2. 归档：`DecayEngine.run_decay_cycle` 会把低分桶移到 `archive/`；`DecayManager.run_cycle` 只统计 `below_threshold`，不归档。

**文件**：`stores/decay_manager.py` `core/context_budget.py` `core/decay_reload.py`

**步骤**
1. `DecayManager.reload_params` / `_apply_config` 读取 `decay.domain_multipliers`（顶层，键 = 卡片类别），在 `CATEGORY_MAP` 之后按类别乘到 λ 上；同时兼容旧路径 `decay.adaptive.domain_multipliers`（读取后合并到同一 dict，工单 D 再把 YAML 收敛到顶层）。
2. `context_budget.py` 预设写入的 `decay.domain_multipliers` 保持不变（已是顶层键），确认 `apply_decay_hot_reload` 能把它送进 `DecayManager`。
3. 归档：**本计划不实现卡片归档**（属新行为，D5）。只在 `run_cycle` 的返回里把 `below_threshold` 的 `card_id` 列表带出来，并在日志打印数量，供以后决策。

**验收**
- 切换一次场景预设（`POST /api/context/preset/{name}`）后，`DecayManager` 日志/状态里能看到新的 multipliers 生效。
- `recall eval` 不变（衰减分不参与浮现打分，见附录 A）。

---

## 工单 B — 前端 & `/api/memories` 家族改读卡片

**前置**：A3。

**文件**
- `frontend/src/api.ts`（凡请求 `/api/memories*` `/api/trace` `/api/recall` `/api/breath` `/api/network` `/api/demo/*` `/api/ingest*` `/api/dedup` 的函数）
- `frontend/src/App.tsx`（`useBucketsQuery`、`MemoryDetail`、`BucketMeta` 类型）
- `frontend/src/components/**`（用到 `valence / arousal / domain / digested / resolved / bucket_type` 的组件；用 `rg` 定位）
- `frontend/src/locales/*`（对应文案）

**字段映射（后端 A3 已按此输出；前端类型按此收）**

| 旧桶字段（前端 `BucketMeta`） | 卡片字段 | 处理 |
|------------------------------|----------|------|
| `id` | `id` | 不变 |
| `name` | `title` | 后端在 `/api/memories` 投影里同时给 `name` 与 `title`（过渡一版），前端改用 `title` |
| `content` | `summary` / `excerpt` | 列表用 `summary`，详情页显示 `excerpt`（原文段） |
| `tags` | `topic_labels` | 后端同时给 `tags`（=labels），前端改用 `topic_labels` |
| `domain` | `category` | 前端改字段名；筛选器选项换成 `VALID_CATEGORIES`（`stores/card_store.py`） |
| `importance` | `importance` | 不变 |
| `pinned` | `pinned` | 不变 |
| `score`（decay） | `score` | 不变（`DecayManager` 写） |
| `valence / arousal` | — | **删除** UI（情绪坐标、色温等） |
| `digested / resolved` | — | **删除** UI |
| `type: "chain"` 伪桶 | `chain_id / node_start / node_end` | 详情页原「chain 节点」展示改为读 `chain_id` 跳转 |
| `created / updated` | `created` / `updated` | 不变 |

**步骤**
1. `rg -n "valence|arousal|digested|resolved|bucket_type|domain" frontend/src` 列出全部触点，逐个处理。
2. `useBucketsQuery` 重命名为 `useMemoriesQuery`（内部仍打 `/api/memories`，避免一次改两层）；`BucketMeta` 类型改名 `MemoryListItem` 并按上表收字段。
3. 移除：演示种子按钮（`/api/demo/*`）、ingest 审批 UI（`/api/ingest*`）、去重按钮（`/api/dedup`）、`/api/breath-debug` 调试面板（如存在）。
4. `npm run build`；手动点一遍：记忆列表、详情、删除、置顶、Immutable、导入、记忆组、网络图、聊天。

**验收**
- `rg -n "valence|arousal|digested|resolved|bucket_type|/api/demo|/api/ingest|/api/dedup|breath-debug" frontend/src` → 0。
- `npm run build` 0 error；记忆页显示的卡片数 = `GET /api/cards` 数。

**禁止**：不改 UI 视觉与交互（D5 精神），只换数据源与字段。

---

## 工单 C — 数据目录清理

**前置**：A5（保证没有代码再读这些文件）。

**范围**：`core/buckets/` 与 Ember 根下的运行时残留。**只删下表列出的项**。

| 路径 | 现状 | 处置 |
|------|------|------|
| `core/buckets/dynamic/` | 2 个 `.md` + **9720 个 `.lock`** | 先把 2 个 `.md` 移到 `core/buckets/_retired_bucket_md/`（不删原文，人工看过后再定），然后**整目录删除** |
| `core/buckets/archive/` | 10 个 `.md` | 同上移到 `_retired_bucket_md/`，目录删 |
| `core/buckets/permanent/` | 空 | 删目录 |
| `core/buckets/cards/*.lock` | 420 个 | 删 `.lock`（`filelock` 在 Windows 上不清理是已知行为）；在 `CardStore.__init__` 里加一次**启动时清理孤儿 `.lock`**（文件存在且无对应写入进行 → 删） |
| `core/buckets/cards/_slice_cache/` | 101 | **保留**（`topic_slicer` 缓存） |
| `core/embeddings.db`（或所在路径） | 213 KB，旧桶向量 | 删 |
| `core/bucket_meta.db` | 2.2 MB | 删 |
| `core/ripple_embeddings.db` | 16 KB，无代码引用 | 删 |
| `core/.engagement_stats.json` | `DecayEngine` 写 | 删 |
| `core/.integrity_log.jsonl` | 578 KB，`integrity.py` 写 | **保留**，但在 `integrity.py` 加 5 MB 轮转（超限重命名 `.1`） |
| `frontend-style-backup/` | 样式备份 | 删（`.gitignore` 已忽略，只是磁盘残留） |
| `backup/` | 空 | 删 |
| `test/data-*-buckets/` `test_buckets/` | 旧评测桶数据（`.gitignore` 已忽略） | 归工单 E3 |

**验收**
- `Get-ChildItem core/buckets -Recurse -Filter *.lock | Measure-Object` → 0。
- `python api.py` 启动后 `core/buckets/` 下**不会重新生成** `dynamic/ permanent/ archive/`（说明 A5 的 `utils.load_config` 改动生效）。
- `GET /api/cards` 数与工单 0 记录一致（证明没误删卡片）。

**禁止**：不删 `cards/*.json` `chains/` `labels/` `groups/` `_slice_cache/` `ember_embeddings.db` `stores/cognitive/` `.conversations.json`。

---

## 工单 D — `config.ember.yaml` 收敛

**前置**：A5。

**文件**：`config.ember.yaml`（489 行）、`core/utils.py`（默认值）、`routers/settings.py`（`GET/PATCH /api/*/settings` 白名单）、`frontend/src` 配置页（若有渲染这些段）

**删除整段（消费者仅旧桶轨，A5 后为 0）**

| 段 | 原消费者 |
|----|---------|
| `matching` | `bucket_manager.py` L94–95 |
| `wikilink` | `bucket_manager.py` L98 |
| `scoring_weights` | `bucket_manager.py` L118 |
| `weight_formula` | `bucket_manager.py` L126 |
| `merge_threshold`（顶层） | `memory_service.hold_with_merge` |
| `memory.merge_at_write` | 同上 |
| `dedup` | `dedup_engine.py` |
| `dehydrator.enabled` 等桶专用键 | `bucket_manager.py` L143、`dehydrator.py` L196（保留 LLM 连接相关键，只删「桶自动打标/合并」开关） |
| `chunk.*` 中除 `embedding_chunk_tokens / embedding_overlap`（`ember_embedding.py` L73 读）以外的键（`max_chars / adjacent_window / ...`） | `bucket_manager.py` L142、`memory_service` L1007 |
| `decay.threshold / skip_startup_cycle / emotion_weights / domain_overrides / adaptive.* / auto_resolve_* / max_archive_per_cycle` | `decay_engine.py` L91–118 |

**收敛（改名 / 上提）**
- `decay.adaptive.domain_multipliers` → 上提为 `decay.domain_multipliers`（A6 已兼容两处；这里只留新路径）。
- `decay` 段最终只保留 `DecayManager` 读的键：`lambda / check_interval_hours / archive_threshold / personal / technical / opinion / domain_mode / power_law / three_state / multi_exposure / domain_multipliers`。

**不动**
- `dehydration`（这是聊天 LLM 快照配置，名字有误导但**不在本计划改名**）
- `surfacing.*`（≈ 60 键，属检索行为，D5）
- `chains / topic_slicing / retrieval / context_budget / sleep / wander / persona / import / context_buffer / chunking.contextual`

**步骤**
1. 逐段删除；每删一段跑 `python -c "from core.utils import load_config; load_config()"`（或等价入口）确认无 KeyError。
2. `routers/settings.py` 若有白名单包含被删键 → 同步删。
3. 前端配置页若渲染被删段 → 工单 B 顺带处理，或本工单补。
4. 在 YAML 顶部加一行注释：`# 旧桶轨配置已于 <日期> 退役，见 docs/history/EXECUTION_PLAN_PROJECT_CLEANUP.md`。

**验收**
- `rg -n 'get\("(matching|wikilink|scoring_weights|weight_formula|merge_threshold|dedup)"' --glob '*.py' --glob '!test/**'` → 0。
- 通用验收全绿；`GET /api/config` 返回不含被删段。

---

## 工单 E — `test/` 分层 & 脱离父目录依赖

**前置**：0；E3 需 A5。可与工单 A 并行推进 E1/E2。

### E1 — 目录分层（只搬不改逻辑）

目标结构：

```
test/
  eval/          # 正式评测入口（保留可运行）
    golden_regression.py
    run_ember_recall_eval.py
    run_corpus_qa_eval.py
    memory_lab.py
    qa_score.py  recall_k.py  score_pipeline.py
  data/          # 评测输入（D4：内容不改，只搬）
    golden_retrieval.json      ← 从 ../tests/ 复制进来（E2）
    qa.json qa_questions.json qa_seed.json assoc_queries.json semantic_traps.json
    segment_07_dialogue.json deep_dive_replacements*.json
    corpus/  marks/  prompts/
  tools/         # 可复用的小工具
    backfill_card_embeddings.py annotate_lab_cards.py import_topic_corpus.py inject_corpus.py svg_to_png.py
  _scratch/      # 一次性探针 / 扫参脚本，全部搬进来，不保证可运行
    analyze_run2.py before_after.py cal_*.py gate_*.py scan_*.py score_sweep.py compare_*.py check_*.py
    preview_*.py print_*.py micro_verify.py patch_kw_calls.py query_score_table.py target_rank_table.py
    smoke_*.py make_p02_config.py gen_*.py card_test_matrix.py card_size_stats.py retrieval_audit.py
    reannotate_t710.py import_t710.py backfill_emb_t710.py run_t710.py compare_t710.py
    inspect_core_buckets.py inspect_golden_store.py config.test.p0_2.yaml
  docs/
    HANDOFF_CORPUS_QA.md TEST_DESIGN_v3.md TEST_PLAN.md standards_diff.md persona_v1.md
  output/        # 不动
```

**步骤**
1. `git mv` 搬文件；`eval/` 内脚本里的相对路径（`Path(__file__).parent / "qa.json"` 之类）改到 `../data/`。
2. `test/eval/*.py` 顶部若有 `sys.path.insert(0, <Ember root>)` 需按新深度调整。
3. `_scratch/` 里的脚本**不修**路径（放弃维护），在 `_scratch/README.md` 写一句「一次性脚本，路径可能已失效」。
4. `.test_token*` 文件删（`.gitignore` 已忽略）。

**验收**：`python test/eval/golden_regression.py`、`python test/eval/run_ember_recall_eval.py --k 1,3,5,10,20 --out-name cleanup_E1` 结果 = 基线。

### E2 — 切断对父目录 `Reverie-v1/` 的依赖

| 触点 | 处置 |
|------|------|
| `golden_regression.py` 里 `GOLDEN_PATH` | **A5 已做**：现读 Ember 内 `test/golden_retrieval.json`（v2 卡片版）。若 E1 要迁到 `test/data/`，注意父 `.gitignore` 第 10 行 `data/` 会整目录忽略 → 需在 `Ember/.gitignore` 加 `!test/data/` 反忽略 |
| `rg -n "Reverie-v1|\.\./tests|\.\./docs|parent\.parent" --glob '*.py' --glob '*.md' --glob '*.yaml'` 出来的其余触点 | 逐个改为 Ember 内路径；文档里引用父目录 `docs/surfacing_pipeline.md` 的地方改为「见父仓 docs」备注即可 |
| Ember 无自己的 `.gitignore`（现依赖父目录） | 新建 `Ember/.gitignore`，从父 `.gitignore` 抄 Ember 相关行并去掉 `Ember/` 前缀 |

**验收**：`rg -n "Reverie-v1" --glob '!EXECUTION_PLAN_PROJECT_CLEANUP.md' --glob '!docs/history/**'` → 0。

### E3 — 评测脚本去桶（需 A5 后）

| 脚本 | 改什么 |
|------|--------|
| `golden_regression.py` | **A5 已做**（护栏必须先跑通）：桶种子转卡片、`card_match` 11 + 卡片版 `active_query` 2、种子 `CardStore.save`、隔离目录 `test/data-golden-cards/`；见 `test/output/cleanup_baseline/COMPLETION_CHECKLIST_A5.md` §3 |
| `run_ember_recall_eval.py` `memory_lab.py` `run_corpus_qa_eval.py` | `rg -n "bucket_mgr|BucketManager|embedding_engine|decay_engine"` 出来的引用改卡片等价物；`--inject` 路径确认写的是卡 |
| `test/data-*-buckets/` `test_buckets/` | 删目录（`.gitignore` 已忽略；重新 `--inject` 可再生） |

**验收**：`golden` 13/13（全卡片轨）；`recall eval` = 基线；`rg -n "bucket_mgr|BucketManager" test/eval test/tools` → 0（A5 后 `test/` 下已为 0，仅剩数据目录待删）。

---

## 工单 F — 根目录文档归档

**前置**：无。可随时做。

| 文件 | 处置 |
|------|------|
| `EXECUTION_PLAN.md` `EXECUTION_PLAN_BACKEND_HARDENING.md` `EXECUTION_PLAN_BATCH_IMPORT_FIX.md` `EXECUTION_PLAN_CAUSAL_CHAIN.md` `EXECUTION_PLAN_GROUP_COLLECTION.md` `EXECUTION_PLAN_IMMUTABLE.md` `EXECUTION_PLAN_M4_GROUP_LOCK.md` `EXECUTION_PLAN_PROJECT_MEMORY.md` `EXECUTION_PLAN_PROJECT_WORKSPACE.md` `EXECUTION_PLAN_SLICE_BACKFILL.md` | `git mv` → `docs/history/`（已完成的计划）；若某份还有未完成工单，在文件顶部加 `> 状态：未完成项已并入 CHORE_LIST.md` 再搬 |
| `ANALYSIS_SUMMARY_SENTENCE_SPLIT.md` `DESIGN_EXCLUSION_NEGATION.md` `Ember检索优化方向分析.md` `前沿检索算法分场景最优方案报告.md` | → `docs/research/` |
| `QA_FACT_DEDUP_PLAN.md` | → `docs/plans/`（D4：延后执行，但保留） |
| `RETRIEVAL_OVERVIEW.md` `CHORE_LIST.md` `DEV_PORTS.md` | **留在根目录**（活文档）；`RETRIEVAL_OVERVIEW.md` 里凡提到 `bucket_manager.search_for_surfacing` 的地方改为 `surfacing_hub.SurfacingHub.search`（A1 后） |
| `EXECUTION_PLAN_PROJECT_CLEANUP.md`（本文件） | 全部工单完成后 → `docs/history/` |
| `CHORE_LIST.md` | 删掉「breath→emerge 改名半完成」条（工单 G 完成后）；新增一条「卡片归档策略待定（A6 备注）」 |

**验收**：根目录 `.md` 只剩 `RETRIEVAL_OVERVIEW.md` `CHORE_LIST.md` `DEV_PORTS.md`（+ 本文件直到收尾）。

---

## 工单 G — `breath → emerge` 命名统一（最后执行）

**前置**：A、B 完成（避免和删代码互相冲突）。

**现状**：MCP 侧已是 `emerge`（`breath` 保留为 alias）；聊天工具 schema（`core/memory_service.py` L47–109）、REST（`routers/breath.py`、`/api/breath`）、前端 `api.ts` / 组件 / locales、部分测试脚本仍叫 `breath`。

**文件**：`server.py` `core/memory_service.py` `core/chat_engine.py`（工具分派表）`routers/breath.py` → `routers/emerge.py` `api.py`（注册 & `_AUTH_EXEMPT_ALWAYS`）`frontend/src/api.ts` `frontend/src/components/**` `frontend/src/locales/*` `test/eval/*.py`（如 `check_breath_path.py` 已进 `_scratch/` 则不管）`RETRIEVAL_OVERVIEW.md` `DEV_PORTS.md`

**步骤**
1. 后端：`breath_data → emerge_data`、`_breath_chat_data → _emerge_chat_data`、聊天工具名 `breath → emerge`（**系统提示词里对模型的工具说明同步**，否则模型会调不存在的工具）。`hold/trace/grow` 名字不动。
2. REST：`POST /api/breath → POST /api/emerge`；`/api/breath` 保留 **一版** 301/别名转发（前端发版后删）。
3. 前端：函数名、按钮文案、locales key 全部改；`rg -n "breath" frontend/src` → 0。
4. MCP：删除 `breath` alias，只留 `emerge`。
5. `CHORE_LIST.md` 第 1 条勾掉。

**验收**
- `rg -n -i "breath" --glob '!docs/history/**' --glob '!test/_scratch/**' --glob '!test/output/**'` → 0。
- 聊天里模型能成功调用 `emerge` 并拿到卡片；`POST /api/emerge` 200。

---

## 附录 A — `core/decay_engine.py` 与 `stores/decay_manager.py` 的关系

**结论：两者是平行兄弟，零代码依赖，各管一条轨；退役 `decay_engine` 对卡片没有任何影响。**

| | `core/decay_engine.py` `DecayEngine` | `stores/decay_manager.py` `DecayManager`（deps 里叫 `card_decay`） |
|---|---|---|
| 衰减对象 | 桶 `metadata` dict（`.md` frontmatter） | `CardStore` 卡片 dict 的 `score` 字段 |
| 公式 | Ebbinghaus + 情绪（arousal）+ 自适应 λ（domain × engagement × richness） | 按 `CATEGORY_MAP`：`个人记忆→personal`（自己重新实现了一份 Ebbinghaus，**没有 import decay_engine**）、`技术记忆→technical`（60 天半衰）、`工作记忆/未分类→work/opinion`（15 天）、project→1.0；另有 `domain_mode` 公式覆盖（power_law / time_weighted / exponential / blended）、three_state、multi_exposure |
| 周期任务 | `run_decay_cycle`：遍历桶 → 自动 resolve → **归档到 `archive/`** → dedup hook → integrity verify；写 `.engagement_stats.json` | `run_cycle`：每 24h 重算并 `card_store.save` 回写 `card["score"]`；**不归档**，只统计 `below_threshold` |
| 读的配置 | `decay.lambda / threshold / check_interval_hours / skip_startup_cycle / emotion_weights / domain_overrides / adaptive.* / auto_resolve_* / max_archive_per_cycle` | `decay.lambda / check_interval_hours / archive_threshold / personal / technical / opinion / domain_mode / power_law / three_state / multi_exposure` |
| 谁启动 | `api.py` lifespan | `api.py` lifespan |
| 热重载 | `core/decay_reload.apply_decay_hot_reload` 对两者各调一次 `reload_params`，共用 `config.decay.*` | 同左 |
| 谁消费它的输出 | 全是旧桶路径：`server.py` breath-hook / pulse；`memory_service` 5 个旧 `_breath_*`、`recall_data` 桶分支；`routers/memories.py` `GET /api/memories` / `/api/recall`；`routers/breath.py`；`routers/network.py` 桶图 | `card["score"]` 被 `memory_service._emerge_card_data` 无 query 排序、`wander/topic_mixer`、`sleep.py`、`network_graph`（卡片图）、`memory_vault_helpers`、`routers/vault.py` 读 |
| 和浮现打分的关系 | 无 | **无**：`card_surfacing` 的 `score_importance_weight / score_recency_weight` 为 0，且用的是 `importance / created`，不读 `card["score"]` → 衰减只影响「无 query 浏览」和 wander/sleep 的排序，不影响召回评测 |

**两条当前的「空转」：**
1. `decay.adaptive.domain_multipliers` 键名已经是卡片类别（`个人记忆/技术记忆/...`），场景预设（`core/context_budget.py` ≈ L508–513）也会写 `decay.domain_multipliers` —— 但**只有 `DecayEngine` 读**，所以对卡片是空操作。工单 A6 把它搬进 `DecayManager`。
2. `DecayEngine` 每个周期还在对 `dynamic/` 里仅剩的 2 个桶跑归档 + integrity，并写 `.engagement_stats.json` —— 纯浪费，A5 删。

**卡片目前没有归档路径**（低分卡只是 `score` 变小，仍在 `cards/`）。这是否需要，属于新行为，不在本计划里做；A6 只把 `below_threshold` 的 id 列表带出来供后续决策。

---

## 附录 B — 终态 `rg` 断言（A5 之后，全部应为 0；`--glob '!test/**' --glob '!docs/**' --glob '!EXECUTION_PLAN_PROJECT_CLEANUP.md'`）

```powershell
rg -n "from bucket_manager|import bucket_manager|BucketManager"
rg -n "from decay_engine|import decay_engine|DecayEngine\b"
rg -n "from dedup_engine|import dedup_engine|DedupEngine"
rg -n "from ingest_engine|import ingest_engine|IngestEngine"
rg -n "from embedding_engine|import embedding_engine|EmbeddingEngine\b"
rg -n "from bucket_meta_index|import bucket_meta_index"
rg -n "from name_writeback|import name_writeback"
rg -n "from memory_query|import memory_query|active_memory_query"
rg -n "from ref_resolver|import ref_resolver|surfacing_search_with_refs|resolve_ref_buckets"
rg -n "from demo_seed|import demo_seed"
rg -n "load_chain_memory_buckets|build_network_graph\("
rg -n "bucket_mgr"
rg -n "\.engagement_stats|bucket_meta\.db|ripple_embeddings|(?<!ember_)embeddings\.db"
rg -n "valence|arousal|digested|resolved" --glob '*.py' --glob '!ember_store.py' --glob '!stores/cognitive/**'   # 认知轨的情绪维度除外，逐条人工确认
```

工单 G 之后追加：

```powershell
rg -n -i "breath" --glob '!docs/history/**' --glob '!test/_scratch/**' --glob '!test/output/**'
```

---

## 附录 C — 风险与回滚

| 风险 | 触发点 | 缓解 / 回滚 |
|------|--------|-------------|
| A1 抽枢纽后返回条目缺键，`_memory_context` 静默过滤掉全部候选 → 聊天没记忆但不报错 | A1 | 验收时打开 `surfacing.auto_surface_on_message: true` 临时跑一轮聊天，看注入头是否出现；不通过则 `git revert` 该 commit |
| `ChainSurfacing.surfacing_search` 内部有隐藏的桶回退（`bucket_mgr.` 引用） | A1 | 步骤 2 要求逐个确认；漏掉会在 A5 删文件时以 `AttributeError` 暴露，回到 A1 补 |
| `dehydrator` 删多了导致 persona 校准 / `_hold_card` 打标失败 | A5 | 删前 `rg -n "dehydrator\.\w+"` 列出方法级消费者，只删 0 消费者的方法 |
| 前端字段改名漏网 → 空白卡片 | B | 后端过渡一版同时输出 `name/title`、`tags/topic_labels`；前端全改完再去掉旧键 |
| 误删 `cards/*.json` | C | 工单 C 白名单制；删除前 `Compress-Archive core/buckets core/buckets_pre_cleanup.zip` 备份，验收通过后删 zip |
| 配置删段后老用户的 `config.ember.yaml` 覆盖文件仍含旧键 | D | `load_config` 对未知顶层键只打 warning 不报错（确认现状即如此） |
| 每个工单结束都有 `git tag cleanup-<工单号>-done` | 全部 | 任一工单失败 → `git reset --hard cleanup-<上一工单>-done` |
