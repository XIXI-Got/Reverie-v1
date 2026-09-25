# Ember 重构执行方案

> 版本：v1 · 2026-07-03
> 方向决策：**卡片系统以 Reverie 轨 CardStore（`buckets/cards/*.json`）为准**，Vestige 轨 SummaryStore 废弃；EventStore / ImpressionStore（聊天事件与用户画像）保留。
> 数据现状：当前仓库仅 9 条 chain、0 张卡片、`stores/cognitive/` 为空、无 embedding DB 文件 → **无需数据迁移**，全部为纯代码改造。

---

## 0. 阅读须知（所有实施人必读）

### 0.1 sys.path 遮蔽规则

`api.py:26-32` 与 `server.py:60-66` 的路径插入顺序使模块解析优先级为：

```
routers > vestige > wander > stores > core > 项目根
```

即 `from card_store import ...` 实际加载 `stores/card_store.py`，`from topic_mixer import ...` 实际加载 `wander/topic_mixer.py`。**`core/` 下的同名文件是被遮蔽的死副本，改了不生效。** 工单 B 会删掉它们；在工单 B 完成前，请确认你编辑的是运行时真正加载的那个文件。

### 0.2 工单依赖关系

```
A（安全）      —— 独立，最先做
B（清理）      —— 独立，建议在 D 之前完成（避免改错文件）
C（配置统一）  —— 独立
D（CardStore 收敛）—— 依赖 B；内部 D1 → D2/D3/D4/D5 可并行
E（hold 统一 + server.py 瘦身）—— 依赖 C；与 D 并行
F（后端性能）  —— 依赖 D（避免在将废弃的代码上优化）
G（前端）      —— 独立；G3 依赖 A2
```

### 0.3 通用验收要求

- 每个工单完成后：`python api.py` 启动无报错，`GET /api/health` 返回 200。
- 涉及聊天链路的工单：Web UI 发一轮消息，确认流式回复与记忆浮现正常。
- 提交信息注明工单编号（如 `[D2] ...`）。

---

## 工单 A：安全修复（P0，约 1 人日）

### A1 移除写/读端点的认证豁免

- 文件：`api.py:139`
- 改动：`_AUTH_EXEMPT_PATHS` 中删除 `"/api/cards/search"` 和 `"/api/live-slice"`，只保留 `"/api/health"`、`"/api/config"`、`"/api/status"`（若前端登录页不依赖 config/status，也一并移除，需先确认 `frontend/src/components/DashboardAuthGate.tsx` 的请求）。
- 验收：未登录时 `POST /api/live-slice`、`GET /api/cards/search` 返回 401；登录后正常。

### A2 修复前端认证失败误放行

- 文件：`frontend/src/App.tsx:108-112`
- 现状：`auth.status()` 请求失败时 `.catch(() => setAuthed(true))` 直接放行。
- 改动：失败时 `setAuthed(false)`，并在 `DashboardAuthGate` 或 App 层显示「无法连接服务器」+ 重试按钮（可复用现有 i18n 键或新增 `auth.connectFailed`）。
- 验收：后端关闭时打开前端，看到错误提示而非完整 UI。

### A3 收窄首次设置窗口

- 文件：`api.py:142-156` 中间件
- 现状：`dashboard_auth.is_setup_needed(config)` 为 true 时放行**所有** `/api/*`。
- 改动：setup 阶段只放行 `/api/auth/*` 与 `/api/health`，其余返回 403（错误信息提示「需先完成初始设置」）。
- 验收：删除 `core/buckets/.dashboard_auth.json` 模拟首装，除 auth 外所有 API 返回 403；完成设置后恢复。

### A4 密码哈希升级 + 登录限速

- 文件：`core/dashboard_auth.py:67-82`、`routers/auth.py`
- 改动：
  1. 哈希从 SHA256+salt 改为 `hashlib.scrypt`（标准库，无新依赖）。存储格式加 `algo` 字段；旧格式验证成功后透明升级重写。
  2. `login` 加内存级失败计数：同 IP 连续 5 次失败后锁 60 秒。
  3. `session_cookie_kwargs()` 在检测到 HTTPS（或配置项 `dashboard.secure_cookie: true`）时设 `secure=True`。
- 验收：旧密码仍可登录且文件被重写为 scrypt 格式；连续错 5 次后返回 429。

---

## 工单 B：死代码与冗余清理（P1，约 0.5 人日）

纯删除，零功能改动。删除后全局搜索确认无残留 import。

### B1 删除 `core/` 下 7 个被遮蔽副本

```
core/card_store.py          core/chain_store.py
core/topic_index.py         core/topic_slicer.py
core/topic_mixer.py         core/spreading_activation.py
core/network_graph.py
```

运行时本就加载 `stores/`、`wander/` 版本，删除无行为变化。

### B2 删除 vestige/ 未接线模块与备份文件

- `vestige/contradiction_fusion.py`、`vestige/metrics.py`：全仓库零引用，删除（git 历史可找回）。
- `vestige/search_pipeline.py`：同样零引用。**本方案不接入它**（检索统一由工单 D/F 按 CardStore 路线做），删除。
- `stores/decay_manager.py.bak`：删除。

### B3 前端死代码

- 删除 `frontend/src/components/` 下：`MemoryDetailModal.tsx`、`AuthGate.tsx`（保留在用的 `DashboardAuthGate.tsx`）、`NewMemoryModal.tsx`。
- `ErrorBoundary.tsx` 不删：在 `main.tsx` 中包裹 `<App />` 启用。
- `package.json` 卸载 `date-fns`、`framer-motion`（先全局搜索确认零引用）。
- `App.tsx:104-105` 的 `chatBoot` / `vaultGroupId` 悬空 state：确认无计划使用后连同 props 一并删除。

### 验收

启动后端 + 前端 build 通过；MCP 模式（`python server.py`）也启动一次确认不受影响。

---

## 工单 C：配置统一（P1，约 0.5 人日）

### C1 统一到 `config.ember.yaml` 单一读写源

- 现状：读取走 `core/utils.py:306-307`（`config.ember.yaml`），持久化走 `routers/deps.py:37, 81-82`（写 `config.yaml`），`server.py:147` 构造 EmberStore 时用 `load_cognitive_config()` 找不存在的 `config.cognitive.yaml`。
- 改动：
  1. `deps.py` 所有 `_patch_*` 写回目标改为 `config.ember.yaml`（与 `load_config()` 同一路径解析逻辑，抽一个 `config_path()` helper 放 `core/utils.py`）。
  2. `server.py:147` 改为 `EmberStore(load_config())`，与 `deps.py:182` 一致。
  3. 删除 `ember_store.load_cognitive_config()`；`EmberStore.__init__` 的 `config` 参数改为必传。
  4. 确认 `config.yaml` 内容合并进 `config.ember.yaml` 后删除 `config.yaml`。
- 验收：改 LLM 配置并保存 → 重启后仍生效；`grep -r "config.cognitive.yaml"` 零结果。

### C2 修复 `_patch_config` 重建 ChatEngine 丢注入

- 文件：`routers/deps.py:346-349`（对比 `211-216` 的完整构造）。
- 改动：重建 `ChatEngine` 时补齐 `impression_store=ember_store.impressions, cognitive_store=ember_store` 等全部参数；建议抽一个 `build_chat_engine(config)` 工厂函数供初始化与 patch 共用。
- 验收：保存配置后发起聊天，`chat_engine.cognitive_store` 非 None（可加日志断言）。

---

## 工单 D：卡片轨收敛到 CardStore（P2 核心，约 3-4 人日）

**目标**：SummaryStore/SummaryCard 全链路退役，所有「认知卡片」消费方改读 CardStore；卡片获得向量与衰减能力。EventStore（聊天事件）与 ImpressionStore（用户画像）**保留不动**。

背景接口说明：
- `EmberStore`（`ember_store.py`）当前组合 events + summaries + impressions + decay。
- CardStore 卡片字段：`id, title, summary, excerpt, category(中文四类), topic_labels, chain_id, segment_group, created/updated` 等，无 user_id（单用户系统，改造时直接去掉 user 维度参数）。
- `ember_embedding.py`（EmberEmbeddingStore）键为 `(item_id, item_type)`，可直接用 `item_type="card"` 存卡片向量，**继续保留**作为卡片/事件向量库。

### D1 卡片向量写入（其余 D 项的地基）

- 文件：`stores/topic_slicer.py`（切片保存卡片处，约 :508 `self.cards.save(rec)`）、`core/live_card_bridge.py`（实时切片保存处）。
- 改动：卡片 save 成功后调用 `ember_embedding.generate_and_store(card_id, "card", f"{title}\n{summary}\n{labels}")`；失败仅 warning 不阻塞。TopicSlicer / LiveCardBridge 构造时注入 `ember_embedding`（从 `deps.py` / `server.py` 传入）。
- 同时在 `CardStore.delete()` 调用方处同步删除向量（`ember_embedding.delete(card_id, "card")`，无此方法则补一个）。
- 验收：导入一段对话并切片后，`ember_embeddings.db` 出现 `item_type='card'` 的行；删卡后行消失。

### D2 认知检索改读 CardStore

- `routers/memories.py:480-504`（`/api/cards/search`）：`ember_store.search_summaries(...)` 改为 CardStore 检索——复用 `core/card_surfacing.py` 的 `CardSurfacing.matching_cards(query)`（文本打分已实现），embedding 可用时叠加 `ember_embedding.search_by_text(query, item_type="card")` 合并去重。返回字段结构尽量保持（id/title/summary/category/score），前端 `lib/api.ts` 对应类型同步微调。
- `routers/breath.py:94-98` 与 `:348-` 的 `_breath_cognitive`：`unified_search`（events+summaries）改为 events 检索（保留）+ CardStore 检索（同上）合并。
- `ember_store.py`：删除 `search_summaries / get_summary / list_summaries_by_category / save_summary / ingest_sliced_cards / unified_search 的 summaries 分支 / save_world_memory / search_world`（后两者零调用）。
- 验收：`POST /api/breath` 带 `use_cognitive=true` 返回卡片命中；`GET /api/cards/search` 正常。

### D3 wander / spread / network / sleep 改读 CardStore

四个模块当前都直接 `sqlite3.connect(ember_store.summaries.db_path)` 读 summaries 表，需统一改为 CardStore + 卡片向量：

- `wander/topic_mixer.py:129-171`：种子采样数据源从 summaries 改为 `CardStore.list_all()`（当前数据量小可直接全量；工单 F 会加索引）；向量检索的 `item_type` 过滤从 `"summary"` 改为 `"card"`；`:565-568` 命中回填标题改用 `CardStore.get()`。
- `wander/spreading_activation.py:71-92, 359-362`：图节点来源同上改 CardStore；边关系用 `topic_labels` 共现 + `chain_id` 同链 + prev/next_card_id。
- `wander/network_graph.py:393-412`（`build_cognitive_network_graph`）：节点/边从 CardStore 卡片构建（label 用 `topic_labels`，分组用 `category`）。
- `core/sleep.py:37-78`（`discover_sleep_bridges`）：候选集合改为 CardStore 卡片 + `item_type="card"` 向量；O(n²) 逐对相似度改为对每张卡调 `ember_embedding` 的 top-k 查询（若无该接口则先保留 n²，工单 F 优化）。
- 各调用方（`routers/network.py`、`routers/maintenance.py`、`server.py:1849`）传参从 `ember_store=` 改为 `card_store=` + `ember_embedding=`（签名统一：`card_store, ember_embedding, config`）。
- 验收：前端 Network 页出图；`POST /api/wander`、`POST /api/spread`、`POST /api/sleep/bridges` 均返回基于卡片的结果。

### D4 卡片衰减（DecayManager 改造）

- 文件：`stores/decay_manager.py`
- 改动：
  1. 打分对象从 `SummaryCard` 改为 CardStore 卡片 dict；分类映射：`个人记忆→personal`、`技术知识→technical`、`观点讨论→opinion`、`未分类→opinion`（半衰期取保守值）。
  2. `run_cycle()` 遍历 `CardStore.list_all()`，把 `score` 写回卡片 JSON（新增字段，不破坏 schema）。
  3. 在 `api.py` lifespan 中 `await card_decay.ensure_started()`（参照 `decay_engine.ensure_started()` 的模式，加同样的 try/except）。
- 说明：桶衰减 `core/decay_engine.py` 不动，两者对象不同（桶 vs 卡片）。
- 验收：启动后日志出现 card decay loop；手动把某卡 `created` 改为一年前，跑一轮后其 `score` 明显低于新卡。

### D5 SummaryStore 退役收尾

- 前置：D2、D3 完成。
- 改动：
  1. 删除 `stores/summary_store.py`、`ember_types.py` 中的 `SummaryCard`（若 EventLogEntry 等无依赖）、`stores/schema.sql` 中 `summaries` 表建表语句（`embeddings` 表若仅 summaries 用也一并清）。
  2. `EmberStore` 重命名职责：只剩 events + impressions + emotion 向量，类名保留（改动面太大不值得），但更新文件头注释说明「卡片已由 CardStore 承担」。
  3. `stores/category_manager.py` 保留（事件分类仍在用）。
  4. 全局 grep `SummaryCard|summary_store|search_summaries` 清零。
- 验收：启动无 ImportError；聊天事件记录（`chat_engine.py:1373 save_event`）与画像注入正常。

### D6 CardStore 加文件锁与写安全（小项）

- 文件：`stores/card_store.py:76-94`
- 改动：`save()`/`delete()` 用「写临时文件 + `os.replace`」原子替换；加模块级 `threading.Lock`（MCP 与 REST 双进程场景由 F 阶段的跨进程锁统一处理，此处先防同进程并发）。
- 验收：现有功能不回归。

---

## 工单 E：hold 语义统一 + server.py 瘦身（P2，约 2-3 人日）

### E1 合并写入语义：merge-or-create 下沉到 MemoryService

- 现状：MCP `server.hold()` 走 `_merge_or_create()`（`server.py:537-639`，写时合并）；REST 走 `MemoryService._hold()`（`core/memory_service.py:233-262`，直接 create + 事后 dedup）。
- 改动：
  1. 把 `_merge_or_create` 逻辑迁入 `MemoryService`（新方法 `hold_with_merge()`），参数化开关：`memory.merge_at_write: true|false`（配置项，默认 true）。
  2. `server.hold()` 与 `MemoryService._hold()` 都调用它；merge 关闭时保持「create + `dedup_engine.schedule_after_write`」行为。
  3. `server.py` 实例化 `DedupEngine` 并接入（当前 MCP 路径完全没有去重）。
- 验收：两个入口分别 hold 相同内容两次，结果一致（合并或去重，取决于配置）；单元验证 merge 阈值行为。

### E2 server.py 瘦身为薄 MCP 适配层（可拆二期）

- 目标：`server.py`（2580 行）中 breath/hold/grow/trace/pulse/recall 等工具的业务逻辑移入 `MemoryService`，server 只做 MCP 参数解析与结果格式化；内嵌的 Dashboard HTTP 路由（与 routers/ 重复的部分）删除，统一由 `api.py` 提供。
- 建议按工具逐个迁移提交（每个工具一个 commit），优先级：hold（E1 已做）→ breath → trace → 其余。
- 验收：MCP 客户端（Claude Desktop）逐工具冒烟；`server.py` 降到千行以内。

---

## 工单 F：后端性能（P3，约 3 人日，依赖 D）

### F1 桶元数据索引，消灭热路径全量扫描

- 现状：`core/bucket_manager.py:1140-1163` 的 `list_all()` 每次 os.walk + 读全部 .md；被 `hybrid_search`（:976）、`decay_engine.run_decay_cycle`（:463）、breath 无 query 模式反复调用。
- 改动：接入/完善 `core/bucket_meta_index.py`（已有雏形）：维护 `id → {path, domain, tags, type, last_active, mtime}` 的持久索引（JSON 或 SQLite），bucket 写/删时增量更新；`hybrid_search` 先用索引过滤候选，仅对候选读正文；decay 周期直接用索引字段打分，归档时才读正文。
- 验收：造 500 个桶，`POST /api/breath` 响应时间对比（目标 <200ms）；衰减周期日志不再逐桶读文件。

### F2 同步 IO 出事件循环

- 认证会话：`core/dashboard_auth.py:145-155` 每请求同步读 `.dashboard_sessions.json` → 加进程内缓存（TTL 5s，登录/登出时失效）。
- `stores/chain_store.py` / `stores/card_store.py` 热路径（`list_all`、`get`）在 async 路由中调用处包 `asyncio.to_thread`（先只处理 `routers/breath.py`、`routers/chat.py`、`routers/vault.py` 的调用点）。
- `core/sleep.py` O(n²)：若 D3 未完成 top-k 化，此处补上（给 `ember_embedding` 加 `search_by_vector(vec, item_type, top_k)`）。
- 验收：并发 20 个请求压 `/api/breath` 时 `/api/health` 延迟不劣化一个量级。

### F3 跨进程写锁

- 场景：`server.py`（MCP）与 `api.py`（REST）可能同时运行，写同一 `buckets/` 目录。
- 改动：`BucketManager` 与 `CardStore` 写路径加文件锁（Windows 兼容方案：`msvcrt.locking` 或 portalocker 依赖，二选一，统一封装在 `core/utils.py`）。
- 验收：双进程并发写同一桶 100 次无损坏/丢失。

---

## 工单 G：前端（P3，约 3-4 人日）

### G1 引入 TanStack Query 数据层

- 安装 `@tanstack/react-query`，`main.tsx` 挂 `QueryClientProvider`。
- 迁移顺序：`buckets`（解决 `App.tsx:114-116` 懒加载导致 Network 页拿残缺对象的问题，Network 页节点详情改 `useQuery(['memory', id])`）→ conversations / memory-groups → config/status。
- 现有轮询统一改 `refetchInterval`：mascot 30s（`ClaudeMascot.tsx:14-27`）、vault slice 4s（`MemoryVaultPage.tsx:653-663`）、import 3s（`ImportMemoryPanel.tsx:12-38`），并在窗口失焦时暂停（Query 默认行为）。
- 验收：Memories → Network → 点节点，详情完整；重复切页不重复全量拉取。

### G2 拆分三个千行组件

- `ChatPage.tsx`（1292 行）→ `chat/ConversationList.tsx`、`chat/MessageStream.tsx`、`chat/MemoryDrawer.tsx`、`chat/ImportPanel.tsx` + `useChatStream` hook（SSE 状态机独立，减少每 token 全页重渲染：streamBuf 移入 MessageStream 内部 state）。
- `NetworkPage.tsx`（1031 行）→ 物理模拟抽 `lib/forceGraph.ts` 纯函数模块；rAF 循环在系统能量低于阈值时暂停，交互时唤醒（修复 :682-697 的永久循环）。
- `MemoryVaultPage.tsx`（753 行）→ 组列表 / Vault 视图 / 导入流程三块。
- 验收：功能不回归；React DevTools 确认流式期间只有消息区重渲染。

### G3 错误处理与格式统一

- 后端：`routers/auth.py` 响应改为全局 `{success, data, error}` envelope（依赖 A 完成后做，前端 `lib/api.ts` 的 auth 特判同步删除）。
- 前端：清理 `.catch(() => {})`（ChatPage 247/254/265/586/713、SearchPage 36、App.tsx 306 等），统一走 sonner toast；`MemoryDetailPanel.tsx:39` 的 `alert` 改 toast。
- `api.ts:97-103` 硬编码中文 `SCORE_LABELS` 改走 i18n。
- 验收：断网操作任一页面均有 toast 提示，无静默失败。

---

## 附录：整体验收回归清单（全部工单合入后）

### 决策记忆（type=decision，P2）

Agent 写入结构化决策时 `bucket_type=decision`（存 `dynamic/`，不新开目录）。结构化字段放 `x_meta`，不扩展 frontmatter 白名单：`why`（理由）、`alternatives`（备选数组）、`outcome`（结果，后续 trace/update 填写）、`session_id`（来源会话）。有效性复用 `resolved`：`resolved=false` 即 still_valid（决策仍生效），`trace(resolved=1)` 标记失效；未 resolved 的 decision 桶在衰减周期中豁免归档（同 pinned），resolved 后按正常衰减归档。

1. 首装流程：设密码 → 登录 → 改密码 → 登出。
2. 聊天：新建会话 → 流式回复 → 记忆浮现注入 → 事件落 EventStore。
3. 导入：粘贴对话 → 切片 → 卡片出现在 Vault → `ember_embeddings.db` 有 card 向量。
4. 检索：`/api/breath`（surfacing / active / cognitive 三模式）、`/api/query`、`/api/cards/search`。
5. 图谱：Network 页出图、wander、spread、sleep bridges。
6. 维护：dedup、桶衰减周期、卡片衰减周期（D4 新增）。
7. 双入口：`python server.py`（MCP）与 `python api.py` 同时运行，hold 行为一致（E1）。
8. 全局 grep 断言：`SummaryCard`、`summary_store`、`config.cognitive.yaml`、`core/card_store` 均零引用。
