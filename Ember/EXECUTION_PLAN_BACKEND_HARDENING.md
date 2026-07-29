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
| #13 源码编码防线 | P1 | 已完成 |
| #7 embedding SQLite 加固 | P2 | 已完成 |
| #8 健康检查升级 | P2 | 已完成 |
| #9 破坏性运维端点加保护 | P2 | 已完成 |
| #11 仓库清理 | P2 | 已完成 |
| #10 全量回归验收 | P2 | 已完成（向量路径见 #14/#15） |
| #12 C3 检索按 collection 过滤 | P2 | 可选，暂不排期 |
| #14 回归深度加固 | P1 | 已完成（34P/5S 离线） |
| #15 开向量的完整回归 | P2 | 脚本就绪（待真实 key 跑） |
| #16 清理仓库根目录旧副本 | P2 | 已完成（迁入 legacy/ + shim） |
| #17 persona_analyzer 在 Ember 缺失 | P1 | 已完成（模块搬入 Ember/core + 陈旧测试修复） |
| #18 persona 风格校准闭环 | P1 | 已完成（客观指标/端点/前端+无 key 自测） |

### 分发建议

- P0、P1 与 P2 的 #7 / #8 / #9 / #11 / #13 均已合入 main 并推送。
- #14 / #16 已落地；#15 脚本已就绪，需真实百炼 key 在本地跑（会产生费用）。
- #17 已修（persona 保留）。#18 已落地（校准闭环；完整 LLM 校准与 #15 同属有 key 环境）。
- #12 是可选功能，计划里已写明"有真实需求再做"，继续搁置。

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

### #14 回归深度加固（P1，新增）

**状态：已完成（2026-07-29）**
- 向量依赖 4 用例改为 SKIP；非空断言已补；dual hold 按 E1 断言同桶（REST-only）。
- 离线跑：`python -X utf8 tests/test_regression_checklist.py` → 34 PASS / 5 SKIP / 0 FAIL。


> 背景：#10 的 tests/test_regression_checklist.py 关闭了 embedding
> （`embedding.enabled: false`，两个引擎也被强制 disable），
> 而多数检索用例只断言 `200 + success`、不看返回内容。
> 实测 8 个检索/图谱端点中有 4 个返回空但仍判 PASS：
> breath cognitive（hits=0）、cards/search（results=0）、
> wander（"Vector roaming not enabled"）、sleep/bridges（"Embedding engine not enabled"）。
> 后果是清单里"检索 OK / 图谱 OK"被高估，且 #7 的向量库 WAL 重构与
> 上一轮的百炼 provider 切换完全没被这套回归碰到。

- 对向量关闭时本就该有结果的用例（breath surfacing / breath query /
  query keyword / network）补非空断言。
- 对依赖向量的 4 个用例改为**显式跳过并打标**（输出 SKIP 而非 PASS），
  让清单读者一眼看出这部分未覆盖，而不是静默通过。
- 修正"双入口"用例：当前只断言两次调用返回非 error 的 dict，
  既未比较两次结果是否一致，也未触碰 MCP 入口。
  按 E1 验收标准改为断言相同内容两次 hold 收敛到同一个桶；
  暂时无法覆盖 MCP 进程的部分，在用例名里注明只覆盖 REST 侧。

**验收**：向量关闭时跑，输出中 SKIP 项与 PASS 项分明；
把依赖向量的断言改成非空后，在向量关闭环境下应为 SKIP、开启环境下应为 PASS。

### #15 开向量的完整回归（P2，新增）

**状态：脚本就绪，待真实 key 验收（2026-07-29）**
- 入口：`python -X utf8 tests/test_regression_with_embeddings.py`
- 无 key 时 SKIP 退出 0；有 key 时跑加固清单 + merge 诊断（写 `tests/merge_diagnosis_last.json`）。
- 离线已知：相同内容 search ≈56.11 < threshold 75 → 不合并；开向量后据此判定环境差 vs E1 回归。


> 需要真实 REVERIE_EMBEDDING_API_KEY，会产生调用费用，故与 #14 分开。

- 在 `embedding.enabled: true` 且配好百炼 key 的环境跑一遍 #14 加固后的清单，
  重点覆盖 #7 的 `_conn()` / WAL 读写路径与百炼 provider 切换。
- 复核一个 #10 期间发现的疑点：配置 `merge_at_write = True` 时，
  相同内容 hold 两次落了 2 个桶。追因为
  `bucket_mgr.search` 对相同内容只给到 56.11 分，低于 `merge_threshold = 75`。
  推测是关闭向量后少了语义分量把总分拉低，需在开向量环境确认是否复现；
  若仍不合并，则属于 E1 的真实回归，需调整阈值或评分口径。

**验收**：向量相关用例全部 PASS 且返回非空；merge 行为结论明确并记录在案。

### #16 清理仓库根目录旧副本（P2，新增）

**状态：已完成（2026-07-29）**
- 根目录扁平 `*.py` / `routers/` 迁入 `legacy/`；根 `api.py`/`server.py` 为 Ember shim。
- `start.ps1` / `start.sh` / Dockerfile / render.yaml / README / `tests/conftest.py` 指向 Ember。


> 仓库根目录仍存有旧的 `api.py` / `routers/` / `core/` 等副本
> （Ripple 时期遗留），部分历史测试会踩到它们（如 cognitive_embedding），
> Ember 主路径不受影响，但会误导搜索与新人。

- 确认根目录副本无任何运行时引用后删除，或统一移入 `legacy/` 并在 README 说明。
- 同步修正会踩到旧路径的历史测试。

**验收**：全仓 grep 无指向根目录旧副本的 import；历史测试要么通过要么明确标记废弃。

### #17 persona_analyzer 在 Ember 缺失（P1，新增）

**状态：已完成（2026-07-29）**
- `persona_analyzer.py` 从 `legacy/` 搬入 `Ember/core/`；Ember 侧依赖
  （`MemoryGroupStore.set_style_profile`、group schema 的 `style_profile`
  字段、`count_tokens_approx` / `now_iso` / `Dehydrator`）本就齐全，是单文件搬迁。
- 三处调用点实测恢复：`get_persona_anchor(cfg, "g_test")` 不再抛异常，
  `build_style_profile` / `attach_style_profile_to_group` / `group_tone_anchor` 均可导入。
- 顺带修掉一批陈旧测试（同批发现，根因有二）：
  - 夹具仍用 Ripple 的 `我：` / `DeepSeek：` 格式，而 Ember 解析器要求
    `[我]` / `[助手]` 方括号（见 `_ROLE_ALIASES`）；
  - #2 认证加固后未补 token，API 段落一律 403/401。
  - 结果：test_persona 15/15、test_import_pipeline 9/9、
    test_memory_group 9/9、test_api 17/17，此前均为失败或无法导入。

> 复核 #16 时发现的既有缺陷，非本轮引入：Ember 有三处 import
> `persona_analyzer`，但该模块只存在于 `legacy/`，Ember 运行时
> （sys.path 只含 Ember 及其子目录）从来解析不到。

调用点与后果：

| 位置 | 保护 | 后果 |
|------|------|------|
| `core/chat_engine.py:1231/1242` → `topic_mode.get_persona_anchor` | 被 `_memory_context` 的 try 兜住（api.py:1300） | **整轮记忆上下文塌成空**，仅留一条 warning |
| `routers/vault.py:136` | 端点自身 try | PATCH `/api/memory-groups/{id}/style-profile` 返回 500 |
| `core/import_conversation.py:199` | try/except + debug 日志 | 风格画像静默不生成 |

第一条影响最大：会话只要绑定了记忆组（`scope_ids` 非空）且走 fresh_page
或轻量开场，`get_persona_anchor(config, group_id)` 就抛 ModuleNotFoundError，
被外层 try 捕获后 `return "", [], meta` —— 记忆注入整体失效，
日志只有 `memory context retrieval failed: No module named 'persona_analyzer'`。

复现：

```python
from topic_mode import get_persona_anchor
get_persona_anchor(load_config(), "g_test")   # ModuleNotFoundError
get_persona_anchor(load_config(), None)       # OK，走默认锚点
```

- 决定 persona 是保留还是下线：保留则把 `legacy/persona_analyzer.py`
  移入 `Ember/core/` 并补依赖；下线则删掉这三处 import 与相关配置。
- `tests/test_persona.py` 在 #16 前 PASS、之后因同一原因失效，
  随本任务一并修复或明确废弃。
- 回归清单补一条"绑定记忆组的会话仍能拿到非空注入"，
  #10/#14 未覆盖流式聊天注入才让这个缺陷长期潜伏。

**验收**：`get_persona_anchor` 传 group_id 不抛异常；绑组会话的记忆注入非空；
style-profile 端点不再 500。

### #18 persona 风格校准闭环（P1，新增）

**状态：已完成（2026-07-29）**
- 核心：`Ember/core/persona_calibration.py`；存盘透传 `constraints`/`calibration`。
- 端点：`POST …/style-profile/calibrate`、`POST …/style-profile/apply`（需登录）。
- 前端：Import 面板校准 / 采纳 / 重跑。
- 无 key 自测：`test_persona` 38P、hardening 19P、regression 35P/5S。

**复核补正（2026-07-29）**

1. **pending 语义漏洞**：`set_style_profile` 在 `tone_anchor` 为空时直接
   `return group` 拒绝写入，导致 `run_calibration` 对**尚无画像的分组**
   只能把校准草稿填进生效字段——状态标着 `pending_confirm`，
   `get_persona_anchor` 却已经返回校准结果，用户没确认就生效了。
   触发路径：`derive_from_import: false`，或导入时 LLM 不可用导致分析失败，
   之后再手动校准。
   已修：`set_style_profile` 在附带 calibration 报告时允许空锚点；
   `run_calibration` 不再回填生效锚点与 traits。空锚点下
   `group_tone_anchor` 返回 None，注入自然回落到配置/内置默认锚点。
   已加 4 条回归用例锁住（新组待确认不生效、注入回落默认、
   采纳后才切换、放弃后仍为空）。
2. **前端构建**：`tsc -b` 因 `queries.ts` 一个未使用的类型导入报 TS6133 而失败。
   该错误在本轮之前就存在（已对比 HEAD 确认），但 `npm run build` 是
   `tsc -b && vite build`，等于 **Dockerfile 第一阶段一直构建不出来**。
   已删除该导入，`tsc` 与 `vite build` 均通过。

**待办（本轮未处理，留给后续）**

- `_trial_reply` 拿到空回复时回退成 `tone_anchor[:80]` 去参与打分，
  会产出一个看似正常实则无意义的分数。建议改为跳过该条留出样本
  并在报告里记数，避免污染总分。
- `min_score_to_apply` 目前只写一个 `below_min_score` 标记，不做拦截。
  配置名容易让人以为是硬门槛，需确认是保持软提示还是改为真拦截。
- `auto_on_import: true` 时校准结果同样停在 `pending_confirm`，
  仍需人工采纳——「自动」名不副实，需确认产品语义。

> 现状：`analyze_conversation_style` 是**一次性**的——让 LLM 读一遍样本，
> 吐出一段 50~120 字的 `tone_anchor` 就直接落库，没有任何环节验证
> "照着这段锚点写出来的东西到底像不像原样本"。
> 本任务补上校准闭环：分析 → 试写 → 对比打分 → 修订 → 用户确认落库。
>
> 产品决策（2026-07-29 已拍板）：手动与自动两种触发都要；
> 打分用客观指标 + LLM 评审结合；锚点改为结构化约束 + 自然语言摘要；
> 校准结果需用户确认后才写入。

#### 18.1 样本切分与留出集

- 入口样本来源：粘贴文本、已导入的 memory group / chain 三选一，
  统一走 `parse_deepseek_chat` → `merge_turns_into_rounds` 复用现有解析。
  注意 Ember 解析器要求 `[我]` / `[助手]` 方括号格式（见 `_ROLE_ALIASES`）。
- **切成校准集与留出集，留出集在分析阶段必须不可见。**
  否则测的是背诵而非泛化，分数会虚高到没有参考价值。
- 留出条数走配置（默认 3）；样本不足 5 轮时跳过校准并明确告知，不要硬跑。

#### 18.2 锚点结构化（对现有 style_profile 的扩展）

`tone_anchor` 保留（注入用的自然语言摘要），新增 `constraints` 承载可量化约束。
纯自然语言描述会让"修订"这一步在同一段模糊文字上打转，分数不收敛。

```jsonc
{
  "tone_anchor": "……",              // 注入系统提示的摘要，保持 50~120 字
  "constraints": {
    "sentence_length": {"target": 18, "range": [8, 32]},
    "punctuation": {"question": 0.15, "exclamation": 0.02, "ellipsis": 0.08},
    "emoji_rate": 0.0,
    "addressing": "不称呼",
    "common_words": ["行", "先说"],
    "paragraph_style": "短段，1~3 句"
  },
  "traits": { /* 现有字段，保持不变 */ },
  "calibration": { /* 见 18.4 */ },
  "analyzed_at": "…", "sample_size": 6
}
```

- **向后兼容**：历史 group 的 `style_profile` 没有 `constraints`，
  读取侧一律按缺省处理，不得因缺字段报错。
- 注入侧注意长度：`format_persona_injection` 会把锚点塞进系统提示，
  结构化约束要压缩渲染（或只渲染偏离最大的几项），别把上下文撑爆。

#### 18.3 试写与打分

试写：对每条留出样本，**只给用户提问 + 草稿锚点**，不带记忆注入、不带其他上下文，
让模型生成回复。隔离变量，确保测的是锚点本身的效果。

打分两条腿，缺一不可：

| 类别 | 指标 | 特点 |
|------|------|------|
| 客观指标 | 平均句长与方差、标点频率（？！…。/百字）、emoji 率、口头禅命中率、中英混用比例、段落数与每段句数、回复长度比 | 确定性、免费、**可写成离线回归用例** |
| LLM 评审 | 语气 / 人格 / 梗与自嘲，各 0~100 + 一句话具体修改建议 | 抓客观指标抓不住的质感，同时产出修订依据 |

- 客观指标按相对偏差归一到 0~100，加权汇总；权重进配置，便于调参。
- 客观指标部分**必须能在无 key 环境跑通并进回归清单**——
  #15 的教训是依赖真实 key 的验收无法常态化。
- LLM 评审输出 JSON，解析失败要有兜底（参考 `_parse_style_json` 的写法）。

#### 18.4 迭代与落库

- 把「草稿锚点 + 各维度差距 + 1~2 组对比样例」喂回 LLM 产出修订版，
  迭代轮数上限走配置（默认 2）。
- **取分数最高的一版，不是最后一版**——后续轮次是可能变差的。
- 校准报告写入 `style_profile.calibration`：

```jsonc
{
  "score": 82,
  "dimensions": {"sentence_length": 90, "punctuation": 78, "tone": 80},
  "rounds_used": 2,
  "holdout_size": 3,
  "samples": [{"user": "…", "reference": "…", "trial": "…"}],
  "calibrated_at": "…",
  "status": "pending_confirm"      // pending_confirm | applied | rejected
}
```

- **`pending_confirm` 阶段不得覆盖生效中的 `tone_anchor`**，
  用户点采纳才转 `applied` 并生效。

#### 18.5 接口与配置

新增两个端点（写操作，按 #2 要求需登录）：

- `POST /api/memory-groups/{gid}/style-profile/calibrate` —— 跑校准，
  返回报告，**不落生效字段**。
- `POST /api/memory-groups/{gid}/style-profile/apply` —— 用户确认后生效。
- 现有 `PATCH …/style-profile`（`routers/vault.py:131`）保留作手动覆盖。

配置（`config.ember.yaml` 现有 `persona:` 段，第 376 行附近）：

```yaml
persona:
  derive_from_import: true      # 保持现状：导入后跑一次性分析
  calibration:
    enabled: true
    auto_on_import: false       # true 时导入后自动跑完整校准（贵）
    max_rounds: 2
    holdout_rounds: 3
    min_score_to_apply: 70
    weights: { sentence_length: 1.0, punctuation: 1.0, tone: 1.5 }
```

自动与手动的分工：`derive_from_import` 维持轻量一次性分析，覆盖大多数场景；
完整校准默认手动触发，`auto_on_import` 打开后才自动跑。
成本参考：迭代 2 轮 + 留出 3 条 ≈ 9 次 LLM 调用。

#### 18.6 前端

落点 `Ember/frontend/src/components/ImportMemoryPanel.tsx`
（已有"语气锚点（可手动覆盖）"的展示与保存）。
加「校准」按钮，展示总分与各维度、试写与原文并排对比，
提供采纳 / 重跑 / 手改三个动作。文案同步 `locales/zh.ts` 与 `en.ts`。

#### 18.7 测试

- 客观指标函数用固定字符串做单测，**不依赖 LLM**。
- 校准主流程用 mock dehydrator（`tests/test_persona.py` 已有现成写法）覆盖：
  留出集隔离、最高分而非最后一版被选中、`pending_confirm` 不覆盖生效锚点、
  样本不足时跳过。
- 两个新端点补匿名 401 用例。
- 回归清单加一条：绑定记忆组的会话仍能拿到非空注入
  （#17 暴露的盲区，#10/#14 都没覆盖流式聊天注入）。

**验收**：无 key 环境下客观指标单测与端点鉴权用例全绿；
有 key 环境跑通完整校准，报告含各维度分数与对比样例；
`pending_confirm` 不影响生效锚点，采纳后 `get_persona_anchor` 返回新锚点；
历史无 `constraints` 的 group 读取不报错。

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
