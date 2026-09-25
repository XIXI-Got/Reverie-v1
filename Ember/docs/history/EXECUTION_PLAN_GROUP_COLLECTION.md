# 执行计划：记忆组集合（collection）字段

> 背景：批量导入后组列表平铺（16 个 Claude 对话组无归属感）。
> 设计决策（已定）：检索保持全局（跨对话记忆是现状行为，不动）；
> collection 仅是组织维度——组结构、一组一链约束、组级锁全部不变。
> 不做组嵌套、不做多链组。

## C1（后端）：collection 字段 + 导入打标

### C1-1 存储
文件：core/memory_group_store.py

- 组文档增加可选字段 `collection: str`（空串=未分类，不建独立实体，纯标签）。
- `create(...)` 增加 `collection: str | None = None` 参数并写入。
- `save()` 保留该字段；列表/详情 payload（含 `chain_group_payload` 不需要）
  在 `enrich_group_list_item`（core/memory_vault_helpers.py）里透出 `collection`。
- 已上锁的组：collection 属于组织元数据，允许在锁定状态下修改
  （immutable 守卫针对内容性写入；此处放行，参照 label 改名的处理方式——
  若 label 改名当前也被锁拦截，则 collection 一致拦截，保持语义统一即可，二选一后在代码注释说明）。

### C1-2 导入打标
文件：core/import_batch.py、core/import_conversation.py、routers/vault.py

- `ImportConversationPipeline.import_text/import_rounds` 增加
  `collection: str | None = None`，传给 `groups.create(...)`。
- `BatchImporter.import_directory` 增加 `collection` 参数；
  claude_export 默认值 `"Claude 导出"`（FormatProfile 加 default_collection 字段）。
  同批次所有对话组 + 导入档案组（mg_import_profile）统一打标。
- `POST /api/import/batch`、`/api/import/batch/upload`、`/api/import/conversation`
  body 接受可选 `collection` 透传。

### C1-3 修改接口
文件：routers/vault.py

- 新增 `PATCH /api/memory-groups/{group_id}` Body: {"collection": "..."}
  （只允许改 collection，其他字段拒绝），便于给已导入的 15 个组补标。
- `GET /api/memory-groups` 返回项带 `collection`；
  支持可选 query `?collection=xxx` 过滤（空值=全部）。

### 验收
- 对已有组 PATCH 打标后，列表返回带 collection；
- 新批量导入的组自动带 "Claude 导出"。

## C2（前端）：组列表按 collection 折叠

文件：frontend/src/components/memoryVault/*、lib/api.ts

- MemoryGroupSummary 类型加 `collection?: string`。
- 组列表按 collection 分节渲染：有 collection 的组折叠在
  可展开的分节标题下（标题显示 collection 名 + 组数），
  无 collection 的组平铺在"未归类"节（或顶部）。展开状态记 localStorage。
- 组详情页显示 collection，并提供编辑入口（内联输入 + 保存，调 C1-3 PATCH；
  给出已有 collection 的 datalist 建议避免拼写分裂）。
- 导入面板（单条 + 批量）加可选"集合"输入框，透传 collection。

### 验收
- 15 个 Claude 组打标后列表折叠为一个分节；
- 新导入自动进入对应分节；改名即时生效。

## C3（可选，低优先）：检索按 collection 过滤

> 默认检索行为不变（全局）。仅当调用方显式传参才过滤。

- 卡片检索链路（/api/cards/search 及 MCP 检索工具）接受可选
  `collection` 参数：先按组 collection 圈定 group_id 集合，
  再按卡片 memory_group_id / chain 归属过滤候选。
  复用 P2 的 x_meta 过滤管线，不新造机制。
- 若工期紧可整体跳过 C3，后续有真实需求再做。

## 提交顺序

C1 → C2（C3 可选）。commit 前缀 feat(collection)。
C1 完成后先用 PATCH 给现有 15 个组补标 "Claude 导出" 验证，再动前端。
