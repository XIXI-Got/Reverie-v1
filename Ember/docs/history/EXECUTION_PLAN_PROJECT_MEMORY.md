# 项目记忆接入执行方案（工单 P1–P3）

> 版本：v1 · 2026-07-04 · 基线：main `ca5af00`（A–G + E2 + M1–M3 已落地）
> 背景：外部 Agent 需接入 Ember 作为项目记忆后端，要求 project_id 过滤、字段精确查询 + 语义搜索、结构化决策字段（why/alternatives/still_valid/outcome/session_id）。
> 决策：**扩展 Ember，不新起 MCP Server**（复用 embedding/衰减/去重/快照/防篡改全套基础设施，避免重回双轨）。
> 接口分界原则：存储结构与检索语义在 Ember 侧（本方案）；「何时写哪层、写什么」的策略在 Agent 侧（工具描述 + prompt），不在本方案范围。
> 合计约 2 人日。依赖：P1 → P2 / P3（P2、P3 可并行）。

---

## P1 · project_id 一等字段 + x_meta 透传槽（0.75 人日）

**目标**：桶支持 `project_id`（可过滤）与 `x_meta`（任意结构化字段，只存取不参与打分）。

**改动**
1. `core/bucket_manager.py`
   - `create()` 新增参数 `project_id: str = ""`、`x_meta: dict | None = None`；写入 frontmatter（`:238-280` 的 metadata 组装块）。`project_id` 规范化为小写去空格；`x_meta` 限制：仅接受可 JSON 序列化的扁平/嵌套 dict，总量 ≤ 8KB（超限报错，防滥用）。
   - `update()`（`:467` 起）：允许更新 `x_meta`（整体替换）与 `project_id`；沿用 M2 的 immutable 拦截。
2. T6 frontmatter 索引（`bucket_manager.py:144` + `core/bucket_meta_index.py`）：加 `project_id` 列，写/删时同步维护；`x_meta` 不进索引。
3. 写入链路透传：
   - `MemoryService.hold_with_merge()` / `_hold()`：透传两个新参数；**merge 候选搜索限制在同 project_id 内**（跨项目内容永不合并）。
   - `dedup_engine`：去重候选对同理限制同 project_id（不同项目允许存在相同内容）。
   - MCP `hold` 工具（server.py）与 `POST /api/memories`（routers/memories.py）：签名加 `project_id`、`x_meta`，工具 docstring 说明用法（Agent 靠它理解接口）。
4. 读取：`GET /api/memories/{id}` 与 breath/query 命中结果的返回体带出 `project_id`、`x_meta`。

**验收**
- hold 带 `project_id="agent-x"` + `x_meta={"why": "...", "session_id": "s1"}` → 落盘 frontmatter 可见，GET 返回完整；x_meta 超 8KB 报 400。
- 两个不同 project_id 下 hold 相同内容 → 不被 merge、不被 dedup；同 project 内行为不变。
- immutable 桶改 x_meta 返回 403（M2 拦截生效）。
- M3 完整性校验对新字段无误报（x_meta/project_id 属内容哈希范围，正常写入走 record_write 更新）。

---

## P2 · 决策记忆层：type=decision（0.5 人日）

**目标**：新增决策记忆类型，承载 why / alternatives / outcome / still_valid / session_id 结构化语义。

**改动**
1. `bucket_manager.create()` 的 type 白名单加 `"decision"`；存储目录归入 `dynamic/`（不新开顶层目录）。
2. 结构化字段约定（**写在 x_meta 内，不新开 frontmatter 白名单**，保持 schema 稳定）：
   ```yaml
   type: decision
   project_id: agent-x
   resolved: false          # 复用现有字段：false = still_valid（决策仍有效）
   x_meta:
     why: "选 CardStore 因为..."
     alternatives: ["方案B: ...", "方案C: ..."]
     outcome: ""            # 后续用 trace 更新
     session_id: "s1"
   ```
   `still_valid` 不新增字段：**`resolved=false` 即决策有效，`resolved=true` 即已失效/被推翻**，复用 trace 的翻转机制与现有工具链。
3. 衰减适配（`core/decay_engine.py`）：`type=decision` 且 `resolved=false` 的桶**不归档**（加入现有 pinned/protected 同款豁免判断）；`resolved=true` 后按正常衰减走。
4. MCP `hold` docstring 与 `EXECUTION_PLAN.md` 附录补充 decision 用法说明（一段即可，供 Agent 工具描述引用）。

**验收**
- 创建 decision 桶 → 跑 decay 周期不被归档；trace 置 `resolved=true` 后满足阈值可归档。
- trace 更新 `x_meta.outcome` 正常；breath 语义搜索能命中 decision 桶正文。

---

## P3 · 检索：project_id 过滤贯通（0.75 人日）

**目标**：所有检索入口支持按 project_id 精确过滤，且过滤走索引不走全量扫描。

**改动**
1. 过滤实现：`bucket_manager.search()` / `hybrid_search()` / `search_for_surfacing()` 加 `project_id: str = ""` 参数——在 domain 预过滤同层（`:774-780`）用 **T6 索引先取该 project 的 id 集合**再进入排序，不逐桶读文件。
2. `core/memory_query.py` `active_memory_query()`：同样加参数；语义（vector）分支把候选限制在 project 集合内（embedding 命中后按 id 集合过滤即可，不动向量库 schema）。
3. 入口贯通（全部透传，不做各自实现）：
   - MCP `breath` 工具 + `MemoryService.breath_data()`：加 `project_id` 参数；
   - `POST /api/breath`、`GET/POST /api/query`：payload 加 `project_id`；
   - `GET /api/memories`：列表支持 `?project_id=` 过滤（走 T6 索引分页）；
   - `GET /api/cards/search`：卡片检索加 project 维度——卡片侧用现有 `memory_group_id` 语义即可，文档中明确「桶用 project_id、卡片用 memory_group_id」的对应关系，本期不给卡片新增字段。
4. 语义搜索与字段过滤的组合语义：`project_id` 是硬过滤（AND），query 为空时退化为「该项目全部记忆按 decay 分排序」——正好给 Agent 一个「项目上下文回放」入口。
5. 工具 docstring / API 文档同步（Agent 接入手册级别的一段说明）。

**验收**
- 造 A/B 两个项目各 20 桶：`breath(query, project_id="A")` 零 B 项目命中；`project_id="A"` + 空 query 返回 A 全量按分排序。
- `GET /api/memories?project_id=A` 分页正确，且日志确认未触发全量 `list_all`（索引路径）。
- 不传 project_id 时所有接口行为与现状完全一致（向后兼容，现有 Web UI 零改动）。

---

## 回归清单

1. 现有全链路（hold/breath/trace/dedup/decay/导入切片/immutable/integrity）在**不传新参数**时行为零变化。
2. P1+P3 组合场景：Agent 典型流程——`hold(project_id, x_meta)` → `breath(query, project_id)` → `trace(outcome 更新)` → decision 失效后 `trace(resolved=1)`。
3. `python -c "import api, server"` 通过；M3 `verify_all` 全绿。

## 给 Agent 侧的接口约定（随工单发给 Agent 开发）

| 能力 | 接口 |
|---|---|
| 写记忆（含决策） | MCP `hold(content, project_id, x_meta, ...)` 或 `POST /api/memories` |
| 语义检索（项目内） | MCP `breath(query, project_id)` 或 `POST /api/breath` |
| 项目上下文回放 | `breath(project_id=..., query="")` |
| 字段读取/更新 | `GET /api/memories/{id}`、`trace`（x_meta.outcome、resolved 翻转） |
| 决策有效性 | `resolved=false` = still_valid；失效用 `trace(resolved=1)` |
| 分层约定 | 语义=普通桶 · 情节=chains/cards · 决策=type:decision · 工作日志=events（现有）· 会话内 scratchpad 不进 Ember |
