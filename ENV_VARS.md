# 环境变量参考

> 统一使用 `REVERIE_*` 前缀。

| 变量名 | 必填 | 默认值 | 说明 |
|--------|------|--------|------|
| `REVERIE_API_KEY` | 是 | — | LLM API Key（脱水、聊天、向量嵌入） |
| `REVERIE_BASE_URL` | 否 | 见 config.yaml | API Base URL |
| `REVERIE_TRANSPORT` | 否 | `stdio` | MCP 传输：`stdio` / `sse` / `streamable-http` |
| `REVERIE_PORT` | 否 | `8000` | HTTP/SSE 监听端口 |
| `REVERIE_BUCKETS_DIR` | 否 | `./buckets` | 记忆桶目录 |
| `REVERIE_HOOK_URL` | 否 | — | Webhook 推送地址 |
| `REVERIE_HOOK_SKIP` | 否 | `false` | 跳过 Webhook |
| `REVERIE_DASHBOARD_PASSWORD` | 否 | — | 预设 Dashboard 密码 |
| `REVERIE_HOST_VAULT_DIR` | 否 | — | Docker 宿主机挂载目录 |
| `REVERIE_DEHYDRATION_MODEL` | 否 | `deepseek-chat` | 脱水 LLM 模型 |
| `REVERIE_DEHYDRATION_BASE_URL` | 否 | 见 config | 脱水 API Base URL |
| `REVERIE_EMBEDDING_MODEL` | 否 | 见 config | Embedding 模型 |
| `REVERIE_EMBEDDING_BASE_URL` | 否 | — | Embedding API Base URL |
| `REVERIE_CORS_ORIGINS` | 否 | localhost 开发地址 | api.py CORS 白名单（逗号分隔） |
| `API_PORT` | 否 | `8080` | `api.py` REST 端口 |

## 说明

- `REVERIE_API_KEY` 也可写在 `config.yaml`，但**强烈建议**用环境变量，避免密钥落盘。
- `REVERIE_DASHBOARD_PASSWORD` 设置后，Dashboard「修改密码」入口会禁用。
- 未设置密码时，密码存于 `{buckets_dir}/.dashboard_auth.json`。

## Webhook 推送格式 (`REVERIE_HOOK_URL`)

设置后，Reverie 在 `breath` / `dream` / hook 命中时异步 POST JSON（5s 超时）。

| 事件名 | 触发时机 |
|--------|----------|
| `breath` | MCP `breath()` 返回 |
| `dream` | MCP `dream()` 返回 |
| `breath_hook` | `GET /breath-hook` |
| `dream_hook` | `GET /dream-hook` |
