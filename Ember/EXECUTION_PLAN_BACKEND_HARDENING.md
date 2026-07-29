# 执行计划：后端加固与收尾优化

> 版本：v1 · 2026-07-29
> 背景：主重构（工单 A–G）、M1–M4 不可变性、P1–P3 项目记忆、批量导入、
> 切片补跑 S1–S3、集合 C1–C2 均已完成。本计划整理剩余的安全加固、
> 稳定性修复与收尾事项，按优先级分发。
> 总评：功能完整度高，工程健壮性中等，安全性有明确短板——
> 单人自用没问题，多人或公网部署前必须完成 P0。

## 任务依赖关系

- 各任务基本独立，可并行分发。
- 仅 #6（测试）建议在 #2、#4 完成后收尾验证。
- 若计划公网部署（pr/deploy-infra 方向），#2、#3 为硬前置。

---

## P0 — 立即执行（数据安全）

### 任务 1：提交工作区改动并推送备份

> 当前 main 领先 origin/main 92 个提交从未推送；工作区还有一批
> 已验证有效但未提交的改动。电脑刚修好，这些工作只存在本地硬盘上。

- 工作区改动拆成两个提交：
  1. `feat(embedding)`：向量服务从 Gemini 切换到阿里百炼
     （`config.ember.yaml`、`ember_embedding.py`、`core/embedding_engine.py`、
     `core/utils.py` 的 env 覆盖修复、embedding DB 迁移允许 item_type='card'）。
  2. `fix(slice)`：切片器分批改造（`stores/topic_slicer.py`：
     8 节点窗口分批、JSON 解析失败对半拆批、机械兜底切片）。
     已验证：最后一次补跑 ok=5 fail=0，当前无待切片链。
- `temp/run-tests` 分支（领先 main 5 个提交：S1/S2/切片按钮 + C1/C2）合回 `main`。
- 所有分支推送 `origin`；已合入的 4 个 `pr/*` 分支可清理。

**验收**：`git status` 干净；`origin/main` 与本地 main 一致。

### 任务 2：修认证豁免漏洞

> 现状：`_AUTH_EXEMPT_PATHS` 按路径豁免、不区分 HTTP 方法，
> 导致完成初始设置后，未登录也能 POST /api/config 修改并落盘
> LLM/embedding 密钥。这是当前最严重的安全问题。

- 文件：`api.py:161-189`、`routers/settings.py`、`server.py:484-507`
- 改动：
  1. 豁免按 HTTP 方法区分：`/api/config`、`/api/status` 仅允许未认证 **GET**
     （若前端登录页不依赖，status 可整体收回登录后）；
     所有 POST/PATCH 配置写必须登录。
  2. MCP 侧（server.py）的 `/ingest`、`/breath-hook`、`/dream-hook`
     为无鉴权写端点，加与 REST 一致的会话/API key 鉴权。

**验收**：未登录 `POST /api/config` 返回 401；未登录 GET 保持可用；
MCP HTTP 模式下未鉴权调用 `/ingest` 被拒绝。

### 任务 3：禁止密钥落盘到 git 跟踪文件

> 现状：`_patch_config` 把 `api_key` 整段写入已被 git 跟踪的
> `config.ember.yaml`，UI 改密钥极易进工作树甚至被误提交。

- 文件：`routers/deps.py:356-365`
- 改动：密钥只写 `.env`（或用户本地已 ignore 的配置文件）；
  或 dump 配置前剥离所有 `api_key` 字段。二选一，代码注释说明取舍。

**验收**：UI 保存密钥后 `git diff config.ember.yaml` 无密钥内容；
重启后密钥仍生效。

---

## P1 — 本周内（稳定性）

### 任务 4：存储层写安全对齐

> 现状：CardStore 已有完整的"跨进程文件锁 + 临时文件 + os.replace"
> 原子写（`stores/card_store.py:113-119`），但其余 store 还是裸 open() 直写。
> MCP 与 REST 双进程同时运行（设计支持的场景）时存在文件损坏窗口。

- 需对齐的位置（照抄 CardStore 现成模式即可）：
  - `stores/chain_store.py:83`（链文件写入）
  - `core/memory_group_store.py:217`（组文件写入）
  - `stores/topic_index.py:223`（话题索引写入）
  - `core/dashboard_auth.py:73`（会话文件，并发登录会丢 session）
  - `core/bucket_manager.py:725`（`touch` 无锁同步写，补锁）

**验收**：双进程并发写同一链/组 100 次无损坏、无丢失。

### 任务 5：进程优雅关闭

> 现状：lifespan shutdown 只停了 embedding worker（`api.py:134-137`），
> 衰减/sleep/dedup 循环全部被硬杀，写到一半的文件可能留下半截状态。

- 文件：`api.py` lifespan
- 改动：shutdown 时依次调用 `decay_engine.stop()`、`card_decay.stop()`、
  `sleep_scheduler.stop()`；取消未完成的 dedup / slice `create_task` 任务
  （vault.py:249,299 的切片任务、api.py:124 的启动 dedup）。

**验收**：关闭时日志显示各循环正常停止；Ctrl+C 后无 Task was destroyed 警告。

### 任务 6：补安全与一致性测试

> 现状：tests/ 有量但偏功能验证，缺负向用例。
> 注意 `.gitignore` 把 `tests/unit|integration|regression` 整目录忽略，
> 先确认不会误伤新增测试。

- 位置：项目根 `tests/` 目录
- 新增用例：
  1. 未登录访问所有写端点返回 401（含 `POST /api/config`，对应任务 2）。
  2. 删卡/删桶后 `ember_embeddings.db` 中对应向量不残留（orphan 检查）。
  3. 双进程并发写 chain 不损坏（对应任务 4）。

**验收**：新用例全绿；任务 2、4 完成前相关用例应为红（验证用例有效）。

---

## P2 — 有空再做（打磨）

### 任务 7：embedding SQLite 加固

- `ember_embedding.py`、`core/embedding_engine.py`：开 WAL
  （对齐 `event_store.py:56` 的做法）；连接改 context manager，
  修异常路径的连接泄漏。

### 任务 8：健康检查升级

- `/api/health` 拆 liveness / readiness（readiness 检查 DB 可读、
  embedding 服务可达）；`/api/status` 含 config_summary 与桶路径，
  收回登录后可见（与任务 2 协调）。

### 任务 9：破坏性运维端点加保护

- `routers/maintenance.py:47-71` 的 `POST /api/maintenance/reset-chains`
  只删链与 topic、不清 cards/向量，且无二次确认。
  加 confirm 参数或环境开关，并顺带级联清理卡片与向量。

### 任务 10：全量回归验收

- 跑一遍 `EXECUTION_PLAN.md` 附录的回归清单：
  首装 → 聊天 → 导入切片 → 检索（breath 三模式/query/cards/search）→
  图谱（network/wander/spread/bridges）→ 维护（dedup/双衰减）→
  MCP 与 REST 双入口 hold 一致性。

### 任务 11：仓库清理

- 删根目录 4 个 `backfill_slices*.log`。
- 6 份 `EXECUTION_PLAN_*.md` 目前未跟踪，决定入库或加 `.gitignore`。

### 任务 12（可选）：C3 检索按 collection 过滤

- 计划已写好（`EXECUTION_PLAN_GROUP_COLLECTION.md` C3 节），
  复用 P2 的 x_meta 过滤管线。原则：有真实需求再做。

---

## 附录：后端完善度审查结论（2026-07-29）

按维度评级（资深后端视角，全量代码审查）：

| 维度 | 评级 | 要点 |
|------|------|------|
| API 层 | 薄弱 | 豁免不分方法（任务 2）；MCP 写端点无鉴权；错误处理统一但无 schema 校验 |
| 存储层 | 一般 | CardStore/BucketManager 有锁，Chain/Group/TopicIndex/会话裸写（任务 4） |
| 后台任务 | 一般 | 循环容错良好；退出不优雅（任务 5）；切片任务无全局互斥 |
| 测试覆盖 | 一般 | 功能测试有量，缺负向/并发/损坏恢复用例（任务 6） |
| 配置与密钥 | 一般 | .env 管理规范，但存在密钥落盘 tracked 文件路径（任务 3） |
| 可观测性 | 偏薄弱 | 文本日志、无 metrics、health 无就绪探针（任务 8） |
| 代码质量 | 一般 | 无 TODO 欠账；宽泛 except 较多但多有日志；无裸 except |

做得好的、不需要动的部分：

- 架构收敛干净：卡片统一 CardStore，SummaryStore 退役无残留；
  MCP/REST 共享 MemoryService，hold 合并语义统一。
- 后台循环容错到位：衰减/切片/去重循环单次异常不会杀死循环。
- 关键路径有工程意识：CardStore 原子写 + 跨进程锁、hash-chain
  完整性审计、统一响应封装、切片失败对半重试 + 机械兜底。
