# 执行计划：批量导入修复（Claude 导出包）

> 背景：批量导入 Claude 官方导出包（conversations.json / memories.json / users.json）
> 显示"导入成功"，但实际 0 组 0 卡。根因已定位并用真实数据复现。
> 测试数据：`D:\AI\记录\data-f853d925-...-batch-0000`（16 对话 / 966 消息）。

## 根因（已复现，勿重复排查）

1. **角色归一化丢失**（commit 56bbe14 引入）：
   `parse_deepseek_chat` 解析出的 role 为中文 `用户`/`助手`，
   但 `merge_turns_into_rounds` 只读 `block.get("user")` / `block.get("assistant")`。
   → 所有轮次为空 → `rounds_to_chain_nodes` 得 0 节点
   → `import_text` 抛 `ValueError`（发生在建组之前，故无组无链无卡）。
   实测：30 turns 解析成功，30 rounds 全空，nodes=0。

2. **前端假成功**：`ImportMemoryPanel.handleBatchImport` 上传路径
   （`api.batchUpload`）只要 HTTP 200 就显示"完成：上传并导入了 N 个文件"，
   不读返回体 `conversations.{ok, failed, skipped}`。实际 ok:0 failed:16 被吞。

---

## B1（P0）：修复解析 + 前端结果展示

### B1-1 角色归一化
文件：`core/import_conversation.py` → `parse_deepseek_chat`

在识别到 role 时立即归一化，turns 只输出英文 role：

```python
_ROLE_ALIASES = {
    "用户": "user", "human": "user", "user": "user", "我": "user",
    "助手": "assistant", "ai": "assistant", "assistant": "assistant",
}
# role_match 后：
role = _ROLE_ALIASES.get(role_match.group(1).strip().lower()
                         if role_match.group(1).isascii()
                         else role_match.group(1).strip())
if role: current_role = role
else: current_role = None
```

注意大小写：英文 alias 用 `.lower()` 匹配；中文原样。
下游 `merge_turns_into_rounds` / `rounds_to_chain_nodes` 不动。

### B1-2 前端读取真实结果
文件：`frontend/src/components/ImportMemoryPanel.tsx` → `handleBatchImport`

上传分支改为与 dir_path 分支一致的结果解析：

```ts
const result = await api.batchUpload(formData)
const c = result.conversations ?? {}
setBatchMsg(`导入完成：成功 ${c.ok ?? 0} / 失败 ${c.failed ?? 0} / 跳过 ${c.skipped ?? 0}`)
if ((c.failed ?? 0) > 0) {
  // 失败条目摘要（title + error）附加显示，最多 5 条
}
```

`api.batchUpload` 的返回类型需要补上 `conversations` 字段声明（`lib/api.ts`）。

### 验收
- 用测试目录跑 `POST /api/import/batch {"dir_path": "...", "apply_slice": false}`：
  期望 `ok:16 failed:0`（或 skipped 覆盖空对话），组列表出现 16 个新组，每组 1 链。
- 前端上传同一目录：显示真实 ok/failed 数。

---

## B2（P0.5）：结构性修正——直接映射，去掉文本往返

现状链路：`Claude JSON → "[用户] xxx\n\n===EMBER===\n\n[助手] yyy" 文本
→ parse_deepseek_chat 正则再解析 → rounds`。两次转换是脆弱源头（本次事故即证明）。

文件：`core/import_batch.py` + `core/import_conversation.py`

1. 新增 `map_conversation_to_rounds(conv, profile) -> list[dict]`：
   直接遍历 `chat_messages`，按 `sender`（human/assistant）配对成轮
   （一个 human + 其后的 assistant 回复 = 1 轮；连续同角色合并），
   保留 `created_at` 时间戳到轮数据。
2. `ImportConversationPipeline` 增加 `import_rounds(rounds, *, title, ...)` 入口，
   与 `import_text` 共用建组/建链/切片逻辑（`import_text` 内部改为
   `parse_text` 后调 `import_rounds`）。
3. `BatchImporter._import_via_pipeline` 改调 `import_rounds`，
   不再经过 `map_conversation_to_text` 文本序列化。
   `map_conversation_to_text` 保留给纯文本粘贴导入路径。

顺带修正：当前"每条消息一轮"使 turn_count 虚高约 2 倍，直接映射后
轮数 = 真实对话轮数。

### 验收
- 16 对话导入后，各链 `nodes[].content` 含 `[用户]`+`[助手]` 成对文本，
  `turn_count` ≈ 消息数/2。

---

## B3（P1）：记忆层归属补齐

> 设计决策（已定）：三层（印象/卡片/链）保持**全局存储**，
> 组是溯源作用域，不为每组复制独立层。以下补齐归属链路。

### B3-1 画像卡归属与幂等
文件：`core/import_batch.py` → `map_profile_text_to_card` / `_import_context_card`

- 固定 ID：`profile_claude_export`（重复导入覆盖更新而非新建）
- `category` 用合法值 `个人记忆`（当前 "personal" 会被 CardStore 强转"未分类"）
- 修复乱码 keywords → `["用户画像", "导入", "context"]`
- 挂组：创建/复用固定组"导入档案"（`source_kind="import:profile"`），
  画像卡写入 `segment_group` 或经该组的链挂靠，保证组视图可见。
  （若卡片无链不可见，可为档案组建一条单节点链承载画像全文。）

### B3-2 批量路径补 embedding
文件：`routers/vault.py` 两个 batch 端点 + `core/import_batch.py`

- `BatchImporter(config, ember_embedding=ember_embedding)`，
  透传给 `ImportConversationPipeline`（单条导入路径已传，批量没传，
  导致批量产生的卡片无向量、语义检索不可见）。
- 画像卡保存后同样调 embedding。

### B3-3 重复导入幂等
文件：`core/import_batch.py` → `_import_conversations`

- 以对话 `uuid` 作 `source_ref`（`import_text(..., source_ref=conv["uuid"])`）
- 导入前查 `MemoryGroupStore`：已存在相同 `source_ref` 的组 → skip（计入 skipped）

### 验收
- 同一目录导入两次：第二次 conversations 全部 skipped，画像卡不重复。
- 任选一张切片卡做语义检索能命中。

---

## B4（P2）：清理

文件：`core/import_batch.py`
- 删除重复的 sys.path 块（12-35 行区域重复了两遍）
- 修复乱码字符串：`source_label="Claude 官方导出"`、docstring 中的 `??`
- 删除 `_import_via_api` / `api_base` 死路径（现全部走 pipeline 直连）

仓库卫生：
- 提交未入库的 `config.ember.yaml`（import / topic_slicing 配置）与
  `core/import_conversation.py` 现存改动（与 B1/B2 合并提交即可）
- 删除仓库根部游离文件 `_dbg.txt`、`_h.py`

---

## 提交顺序

B1 → B2 → B3 → B4，各自独立提交，消息格式沿用 `fix(import): ...`。
B1 完成后即可先用真实目录验证端到端（`apply_slice=false` 快速验证建组建链，
再开 `apply_slice=true` 验证切片出卡；200 轮大对话切片需数分钟属正常）。
