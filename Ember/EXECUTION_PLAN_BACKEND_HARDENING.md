# 执行计划：后端加固与收尾优化

> 版本：v2 · 2026-07-29（P0 + P1 完成后更新）
> 背景：主重构（工单 A–G）、M1–M4 不可变性、P1–P3 项目记忆、批量导入、
> 切片补跑 S1–S3、集合 C1–C2 均已完成。本计划整理剩余的安全加固、
> 稳定性修复与收尾事项，按优先级分发。

## 进度总览

| 任务 | 优先级 | 状态 |
|------|--------|------|
| #1 提交推送备份 | P0 | 已完成 |
| #2 修认证豁免漏洞 | P0 | 已完成 |
| #3 禁止密钥落盘 | P0 | 已完成 |
| #4 存储层写安全对齐 | P1 | 已完成（含 Windows 补丁） |
| #5 进程优雅关闭 | P1 | 已完成 |
| #6 补安全与一致性测试 | P1 | 已完成（11 用例全绿） |
| #13 源码编码防线 | P1 | 待分发（新增） |
| #7 embedding SQLite 加固 | P2 | 待分发 |
| #8 健康检查升级 | P2 | 待分发 |
| #9 破坏性运维端点加保护 | P2 | 待分发 |
| #11 仓库清理 | P2 | 待分发 |
| #10 全量回归验收 | P2 | 已完成（2026-07-29，39/39 自动化清单） |
| #12 C3 检索按 collection 过滤 | P2 | 可选，暂不排期 |

### 分发建议

- #13 / #7 / #8 / #9 / #11 相互独立，可并行分给不同的人。
- #10 必须等 #7–#9 全部合入后再做，否则要回归两遍。
- #12 是可选功能，计划里已写明"有真实需求再做"，本轮可跳过。

---

## 已完成部分（存档，无需再分发）

### #1 提交推送备份

三组改动分别提交（embedding 切换 / 切片器分批 / 安全修复），
`temp/run-tests` 合回 `main` 并推送 origin。

### #2 修认证豁免漏洞

`api.py` 的豁免改为按 HTTP 方法区分：`/api/config`、`/api/status`
仅未登录 GET 可达，写操作一律需登录；`server.py` 的 `/ingest`、
`/breath-hook`、`/dream-hook` 三个 MCP 端点补 `_require_auth()`。

验证：未登录 POST `/api/config` 与 PATCH `/api/config/embedding-enabled`
均返回 401，未登录 GET 仍 200。

### #3 禁止密钥落盘

`routers/deps.py` 改为把密钥写 `.env`（`REVERIE_API_KEY` /
`REVERIE_EMBEDDING_API_KEY`），dump YAML 前剥离 `api_key`；
`core/env_config.py` 新增 `write_env_var()` / `project_env_path()`。

验证：UI 保存密钥后 `config.ember.yaml` 不含密钥，`.env` 中可读到。

### #4 存储层写安全对齐

`core/utils.py` 新增 `atomic_json_write` / `atomic_text_write`
（跨进程文件锁 + 临时文件 + `os.replace`），已接入 chain、group、
topic_index、会话文件与 bucket touch。

补充修复（v2）：Windows 上只要目标文件仍有打开的句柄，`os.replace`
就抛 `PermissionError`，而 `ChainStore.get()` 等读取路径并不参与写锁，
导致并发读写时**写入丢失**（文件不损坏，但那一次写没生效）。
已加 `_replace_with_retry()` 做有界重试（20 次 × 50ms）。

验证：并发 2 线程 × 50 次写同一条链，无异常、无丢失，连跑 3 次稳定。

### #5 进程优雅关闭

`api.py` lifespan 关闭时依次停止 decay、card_decay、sleep_scheduler、
embedding worker，并通过新增的 `core/bg_tasks.py` 追踪并取消
fire-and-forget 任务（dedup、vault 切片、import 切片）。

验证：实际启动服务后关闭，日志四个循环均打印正常停止，无
`Task was destroyed` 警告。

### #6 补安全与一致性测试

`tests/test_backend_hardening.py`，覆盖未登录写返回 401、
未登录 GET 可用、密钥不进 YAML 而进 .env、并发写链不损坏不丢失。

补充修复（v2）：原用例只校验最终 JSON 能否解析，写线程抛出的异常被
`threading` 吞掉，导致 #4 的 Windows 缺陷被误报为 PASS。已改为收集
写线程异常并单独断言。**后续所有并发用例都要遵循这一点：
线程内异常必须显式收集并判定，不能只看最终产物。**

验证：11 用例全绿。

---

## 待分发任务

### #13 源码编码防线（P1，新增）

> 背景：`core/bg_tasks.py` 曾被以 UTF-16 编码提交，含 564 个空字节，
> Python 直接报 `SyntaxError: source code string cannot contain null bytes`。
> 而 `api.py` 在 lifespan 中无 try/except 地 import 它，
> 后果是**服务完全无法启动**。同一编码问题也命中过本目录的 md 文档。
> 该文件已修复，但需要防止复发。

- 加一个提交前检查（pre-commit hook 或 CI 脚本）：
  扫描待提交的 `.py` / `.md` / `.json` / `.yaml`，
  若前 4KB 内出现空字节（`\x00`）则拒绝提交并提示编码错误。
  参考实现：读文件头部字节判断，跳过 `.png/.ttf/.otf/.jar` 等二进制后缀。
- 顺带在 `.gitattributes` 中为源码类型显式声明 `text` 属性，
  让 git 在 diff 阶段就能暴露"被当成二进制"的异常。

**验收**：故意造一个 UTF-16 的 .py 提交时被拦下；
全仓扫描当前 496 个受版本控制文件，除 png/ttf/jar 外无空字节文件。

### #7 embedding SQLite 加固（P2）

- `ember_embedding.py`、`core/embedding_engine.py`：开 WAL
  （对齐 `stores/event_store.py:56` 的做法）；连接改 context manager，
  修异常路径的连接泄漏。

### #8 健康检查升级（P2）

- `/api/health` 拆 liveness / readiness（readiness 检查 DB 可读、
  embedding 服务可达）。
- `/api/status` 含 config_summary 与桶路径，考虑收回登录后可见
  （#2 已限制为仅 GET 匿名，此项进一步收紧，需先确认前端登录页不依赖）。

### #9 破坏性运维端点加保护（P2）

- `routers/maintenance.py:47-71` 的 `POST /api/maintenance/reset-chains`
  只删链与 topic、不清 cards/向量，且无二次确认。
  加 confirm 参数或环境开关，并顺带级联清理卡片与向量。

### #11 仓库清理（P2）

- 删根目录 4 个 `backfill_slices*.log`。
- 6 份 `EXECUTION_PLAN_*.md` 已随本轮提交入库，后续新增计划文档
  统一放这里，不再游离于版本控制之外。

### #10 全量回归验收（P2，已完成）

- 跑一遍 `EXECUTION_PLAN.md` 附录的回归清单：
  首装 → 聊天 → 导入切片 → 检索（breath 三模式 / query / cards/search）→
  图谱（network / wander / spread / bridges）→ 维护（dedup / 双衰减）→
  MCP 与 REST 双入口 hold 一致性。
- 重点关注本轮改动的影响面：认证收紧后前端各页是否仍正常、
  密钥改存 .env 后重启是否仍生效、原子写接入后导入切片是否正常落盘。

### #12 C3 检索按 collection 过滤（P2，可选）

- 计划已写好（`EXECUTION_PLAN_GROUP_COLLECTION.md` C3 节），
  复用 P2 的 x_meta 过滤管线。原则：有真实需求再做。

---

## 附录 A：后端完善度审查结论（2026-07-29）

按维度评级（资深后端视角，全量代码审查）。括号内为本轮处理情况。

| 维度 | 原评级 | 要点 |
|------|--------|------|
| API 层 | 薄弱 | 豁免不分方法、MCP 写端点无鉴权（#2 已修）；无 schema 校验（未处理） |
| 存储层 | 一般 | Chain/Group/TopicIndex/会话裸写（#4 已修，含 Windows 补丁） |
| 后台任务 | 一般 | 循环容错良好；退出不优雅（#5 已修）；切片任务无全局互斥（未处理） |
| 测试覆盖 | 一般 | 缺负向/并发用例（#6 已补 11 例）；损坏恢复场景仍缺 |
| 配置与密钥 | 一般 | 密钥落盘 tracked 文件（#3 已修） |
| 可观测性 | 偏薄弱 | 文本日志、无 metrics、health 无就绪探针（#8 待做） |
| 代码质量 | 一般 | 无 TODO 欠账；宽泛 except 较多但多有日志；无裸 except |

做得好的、不需要动的部分：

- 架构收敛干净：卡片统一 CardStore，SummaryStore 退役无残留；
  MCP/REST 共享 MemoryService，hold 合并语义统一。
- 后台循环容错到位：衰减/切片/去重循环单次异常不会杀死循环。
- 关键路径有工程意识：CardStore 原子写 + 跨进程锁、hash-chain
  完整性审计、统一响应封装、切片失败对半重试 + 机械兜底。

## 附录 B：本轮的两条经验

1. **提交前确认源码文件编码。** UTF-16 的 .py 在 git 里显示为
   `Bin 0 -> N bytes`，看提交统计就能发现异常；这类文件 Python 无法导入，
   若被无保护地 import 会直接导致服务起不来。已由 #13 建立防线。
2. **并发测试不能只看最终产物。** 线程内异常默认只打到 stderr，
   不会让测试失败。必须显式收集线程异常并断言，否则"写入全部失败"
   这类问题会被判成 PASS。
