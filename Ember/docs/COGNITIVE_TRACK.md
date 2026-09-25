# 认知轨（cognitive track）

> 支线：`cognitive.enabled`（默认 `true`）。关闭后 `ember_store = None`，不写 `stores/cognitive/cognitive.db`。

## 存什么

- **事件日志**：对话轮次、工具调用、浮现结果等结构化事件（`event_store` / `schema.sql`）。
- **用户印象**：跨轮情绪/偏好摘要（`impression_store`），供衰减倍率等可选读取。

## 谁写 / 谁读

| 写入 | 读取 |
|------|------|
| `chat_engine` 每轮 `save_event`、印象更新 | `routers/emerge.py`（事件检索通道） |
| `routers/memories.py` / `vault.py` 部分导入路径 | `DecayManager._apply_user_decay_prefs`（需 `impression_store`） |
| `import_batch`（批量导入侧写） | 前端无专用页；Network / 聊天间接感受 |

## 与卡轨的关系

同一对话往往 **卡轨（CardStore + 链）与认知轨双写**：卡片是检索主数据面；认知轨是行为/情绪时间线。二者未合并，检索主线不依赖 cognitive.db。

## 后续方向（未实施）

- 将高价值事件投影到卡片元数据或链注释，减少双写维护成本。
- 合并或弱化 `impression_store` 与 persona `style_profile` 的重叠职责。

详见分支计划 H5 / `CHORE_LIST.md`。
