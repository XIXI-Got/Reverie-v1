# Ember API 与入口面（终态摘要）

> 事实来源：分支功能整理 §1 矩阵 + 2026-09-25 代码。REST 鉴权见 `dashboard_auth`。

## 功能开关（YAML `*.enabled`，默认）

| 键 | 默认 | 作用 |
|----|------|------|
| `projects` | true | `/api/projects`、MCP `file_*`、聊天项目模式 / `version_log` |
| `cognitive` | true | `cognitive.db` 事件与印象 |
| `persona` | true | style-profile、导入人格校准 |
| `wander` | true | `/api/wander*` |
| `sleep` | true | `/api/sleep*` |
| `spreading_activation` | true | `/api/spread*` |
| `retrieval.query_expansion` | false | 检索同义扩展 |
| `embedding.enabled` | 见 YAML | 向量通道 |
| `lab_store` | 环境/配置 | 测试台 lab wipe |

## REST 三栏

### 前端在用

聊天、导入、记忆库、Config、Network：`/api/conversations*`（含消息流）、`/api/config`、`/api/emerge`、`/api/import/*`、`/api/memory-*`、`/api/cards*`、`GET /api/recall`、`/api/projects`（闸关则 404）、`/api/network`、`/api/wander`、`/api/spread`、`/api/sleep`、`/api/session`、`/api/tick`、`/api/memory-match/settings`、上下文与场景预设等。

### 仅 MCP / 脚本 / 运维

| 标签 | 路径 |
|------|------|
| `[eval]` | `GET /api/cards/search`、`POST /api/contextualize` |
| `[ops]` | `GET /api/integrity`、`POST /api/maintenance/reset-chains`、`POST /api/memories/purge`（lab）、`POST /api/live-slice`、`GET/POST /api/associations` |

MCP（`server.py`）：`emerge` `hold` `grow`（别名）`trace`（暂停）`pulse` `recall` `tick`；`projects.enabled` 时另有 `file_list` `file_read` `file_write` `file_mkdir` `file_restore`。无 MCP 包装的 wander/sleep/spread → **仅 REST**。

### 聊天内建

- **工具**：`emerge` `hold` `trace`（与 MCP 语义对齐）。
- **命令**：`/query`、`@ref` 引用解析。

## 数据面（谁写谁读）

| 路径 | 说明 |
|------|------|
| `core/buckets/{cards,chains,labels,groups,derived,projects}` | 卡片/链/组/项目沙盒 |
| `ember_embeddings.db` | 向量索引 |
| `stores/cognitive/cognitive.db` | 认知轨（`cognitive.enabled`） |
| `.integrity_log.jsonl` / snapshot / version_log | 审计与项目 changelog |
