# M4 · 记忆组/链锁定执行方案

> 版本：v1 · 2026-07-04 · 基线：main `7737808` + 工作区未提交的 vault 改动
> 背景：M2 的 immutable 只覆盖桶（BucketManager）和卡片（CardStore），**链（ChainStore）和组（MemoryGroupStore）无防改保护**，M3 哈希审计同样未覆盖——导入记忆的原始对话链可被删除/重切片而无锁定与检测手段。
> 目标：组级一键锁定，「导入一批记忆 → 锁组」成为完整存证动作。
> 合计约 0.75 人日 + 0.25 人日收尾清理。

---

## 前置：M4-0 · 提交现有 vault 未提交改动（0 人日）

工作区现有 8 个文件的未提交改动（live_card_bridge 状态修复、组预览/统计、前端 stats 行、start.bat）已通过评审，先单独一笔 commit（建议 `[vault] Group preview/stats + live bridge state fix`），M4 在其上进行，避免混批。

---

## M4-1 · 组级 immutable 锁定（0.75 人日）

**语义**：组文档 `immutable: true` 时，**组 + 组内全部链 + 组内全部卡片**整体只读。锁的是组，链/卡不单独加字段——判断统一走「所属组是否锁定」。

**改动**
1. `stores/chain_store.py`：`save()` / `delete()` 入口加守卫——链的 `memory_group_id` 所属组若 `immutable=true`，抛 `MemoryImmutableError`（复用 M2 异常）。组查询加进程内 TTL 缓存（几秒即可），避免每次写链都读组 JSON。
2. `stores/card_store.py`：M2 已有卡片级守卫，扩展一条：卡片 `memory_group_id`（或经 chain_id 反查）所属组锁定时同样拒绝 save/delete。
3. `core/memory_group_store.py`：`save()` 对锁定组仅允许改 `immutable` 字段本身（解锁）；`register_chain`/`unregister_chain`/`set_style_profile` 对锁定组直接拒绝。
4. 上层适配（照 M2 的语义表）：
   - `import_conversation.clear_group_import()`：目标组锁定 → 抛错；
   - `routers/vault.py` 的 `DELETE .../imported-chain`、`POST /api/chains/{id}/slice`（重切片）：捕获异常返回 403；
   - `live_card_bridge.check_and_slice()` 与 `/api/live-slice`：目标链所属组锁定时静默跳过（写日志），不报错打断聊天；
   - `topic_slicer.slice_chain(apply=True)`：锁定组拒绝写卡。
5. 端点：`POST /api/memory-groups/{gid}/immutable`（body `{on: bool, password: str}`），照 M2 模式调 `dashboard_auth.verify_any_password`，解锁写 EventStore 留痕。
6. 默认 live 组（`mg_reverie_live`）**不允许锁定**（实时聊天要持续写入），端点直接拒绝。
7. 前端（可选 0.25 人日内）：组条目加锁图标 + 锁定/解锁开关（复用 M2 详情面板的确认交互）。

**验收**
- 导入一组 → 锁定 → 依次执行：删除组内链、清空组、重切片、slice_chain、手动 live-slice、改组 label——全部被拒（403 或静默跳过，按上表）；解锁后恢复。
- 锁定组的**桶**不受影响（组锁只管链/卡/组文档，桶由 M2 自身的 immutable 管）。
- 解锁需密码，错误密码 401，EventStore 有留痕记录。
- 锁定默认 live 组返回 400。
- grep 断言：路由层无组锁定判断逻辑（全部在 store 底层）。

---

## M4-2 · M3 审计覆盖链与组（0.25 人日）

**改动**
1. `core/integrity.py` 的 `record_write()` hook 接入 `ChainStore.save/delete` 与 `MemoryGroupStore.save`（`item_type` 新增 `"chain"` / `"group"`）。
2. 哈希规范化：链哈希 = 节点内容序列（排除 `updated` 等系统字段）；组哈希 = `{id, label, chain_ids, immutable}` 排序 JSON。
3. `verify_all()` 扩展到两类新对象；`GET /api/integrity` 报告分类型计数。
4. M1 快照本已覆盖 chains/groups 目录（git add -A），确认数据目录 `.gitignore` 未排除即可，无需改动。

**验收**
- 手工改一个链 JSON 的节点内容 → `verify_all` 的 `modified` 命中；删组 JSON → `missing` 命中。
- 500 链规模全量校验仍 <2s。

---

## M4-3 · 评审遗留小修（0.25 人日，可与 M4-1 同批）

1. `core/live_card_bridge.py` 的模块级 `_SLICE_STATE` 增加清理：对话删除路径（`routers/chat.py` 的 DELETE conversation）调用 `live_card_bridge.clear_state(conv_id)`（新增函数）；防 conv_id 复用继承旧累积。
2. `core/memory_vault_helpers.py`：`enrich_group_list_item` 的调用方把一次 `CardStore.list_all()` 结果作为参数传入，`_cards_for_chain` 改为字典过滤，消除组列表 O(组×链×全卡)。数据量小属优化项，随批做掉即可。

**验收**：删除对话后 `_SLICE_STATE` 无该 conv 残留；组列表接口行为不变。

---

## 回归清单

1. 未锁定组的导入/切片/删除/live-slice 全流程行为零变化。
2. M4-1 验收矩阵 + M4-2 篡改双场景。
3. 聊天主路径（live 组持续写入）不受任何影响。
4. `python -c "import api, server"`、`npm run build` 通过；M3 `verify_all` 全绿。
