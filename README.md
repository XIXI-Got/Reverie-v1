# Reverie

一个给 AI 用的长期共同记忆系统。带自定义标签、会自然衰减、能在向量空间里随机漫游的记忆层。通过 MCP 或 REST API 接入任意 AI，配套 React 仪表盘供观察与管理。

A long-term shared memory system for AI — custom tagging, natural decay, vector wandering, dialogue chains, and a React dashboard. Connects via MCP or REST API.

---

## 快速开始 / Quick Start

### Windows · 一键启动（推荐）

1. **安装环境与依赖**：双击 `install.bat`
   - 自动检测 Python 3.12+ 与 Node.js 20+，安装后端 / 前端依赖，并从 `config.example.yaml` 生成 `config.yaml`。
2. **填入 API Key**：用文本编辑器打开 `config.yaml`，把你的 key 填到 `dehydration.api_key`
   - 可留空——留空仍可运行，只是向量化与内容压缩功能不可用。
   - 推荐免费 Key：[Google AI Studio](https://aistudio.google.com/apikey)；也支持 DeepSeek、Ollama、vLLM 等任意 OpenAI 兼容 API。
3. **启动**：双击 `start.bat`
   - 自动检查 Ollama / embedding 模型，并在三个窗口分别拉起 MCP(8000)、REST API(8080)、前端(5173)。
4. 浏览器打开 **http://localhost:5173**

> 关闭对应窗口或在其中按 `Ctrl+C` 即可停止某个服务。

### 手动启动 / 其他平台

```bash
git clone <your-repo-url>
cd reverie

cp config.example.yaml config.yaml      # 然后编辑 config.yaml 填入 dehydration.api_key
pip install -r requirements.txt
cd frontend && npm install && cd ..

# 三个进程分别启动：
python server.py                                   # MCP（stdio，本地客户端）
# 或 HTTP 模式（网页 / 远程接入）：
REVERIE_TRANSPORT=streamable-http python server.py # 端口 8000
python api.py                                      # REST API，端口 8080
cd frontend && npm run dev                         # 前端，端口 5173
```

| 进程 | 命令 | 端口 |
|------|------|------|
| MCP + 认证 | `python server.py`（或加 `REVERIE_TRANSPORT=streamable-http`） | 8000 |
| REST API | `python api.py` | 8080 |
| 前端 | `cd frontend && npm run dev` | 5173 |

> API Key 也可通过环境变量 `REVERIE_API_KEY` 提供。Embedding 默认走 Ollama（`config.yaml` → `embedding.base_url`），可设 `embedding.enabled: false` 关闭，或改用云端 API。

### Docker

```bash
cp config.example.yaml config.yaml      # 编辑填入 api_key
docker compose up -d
```

验证：`curl http://localhost:8000/health`，仪表盘 `http://localhost:8000/dashboard`。

---

## 它是什么 / What is this

大多数 AI 没有跨对话记忆。Reverie 给它一套持久记忆层，并配一个"温柔回望"的仪表盘——记忆属于对话双方，自然遗忘交给衰减曲线，而非手动删除。

Most AI has no cross-conversation memory. Reverie gives it a persistent memory layer and a dashboard for quietly observing it — memories belong to both parties; natural forgetting is handled by decay curves, not manual deletion.

---

## 核心功能 / Features

- **记忆存储**：`hold` 存单条、`grow` 归档长文本（按语义边界自动分层切片）
- **自定义标签**：interest / want_to_discuss / novelty / actionability / certainty / personal_relevance 等多维评分，权重全部 `config.yaml` 配置，无硬编码
- **混合检索**：BM25 关键词 × 语义余弦 × 时间激活因子，上下文感知拼接
- **记忆卡片 / 对话链**：cards + 标签索引 + chain 叙事，支持时间线与节点定位
- **衰减引擎**：改进艾宾浩斯曲线，低于阈值自动归档；news 等外部知识独立更快衰减
- **睡眠模式**：零 LLM 的 numpy 矩阵聚类，发现跨簇关联并写回 relations
- **向量漫游**：高兴趣闲置记忆 softmax 凸组合，浮现意外关联话题
- **知识引擎**：技术知识 + 讨论观点双通道，带反馈学习
- **外部知识通道**：`/ingest` 注入，仪表盘人工审核后入库
- **对话风格画像**：导入对话时可由 LLM 分析并绑定到记忆组，延续上下文语气
- **思考链显示**：兼容 reasoning_content 与 `<thinking>` 标签，仪表盘可折叠查看

---

## 接入方式 / Integration

### MCP（推荐）

在客户端 MCP 配置中添加：

```json
{
  "mcpServers": {
    "reverie": { "type": "streamable-http", "url": "http://localhost:8000/mcp" }
  }
}
```

接入后 AI 可直接调用 `breath` / `hold` / `grow` / `recall` / `sleep` / `wander` / `trace` / `pulse` 等工具读写记忆。

### REST API

```
GET  /api/memories     查询记忆（游标分页）
POST /api/memories     存入记忆
POST /api/breath       检索 / 浮现
POST /api/wander       向量漫游
POST /api/sleep        后台聚类
POST /api/ingest       注入外部知识
GET  /api/status       系统状态
```

统一响应格式：`{ "success": true, "data": ..., "error": null }`

---

## 仪表盘 / Dashboard

React 前端，Dawn（清晨暖色）/ Dusk（暗夜玻璃）双主题。

| Tab | 功能 |
|---|---|
| 共同记忆 | 记忆卡片墙，只读观察，支持 pin |
| 探寻 & 浮现 | 调用 breath，实时查看检索结果 |
| 关系网络 | Canvas 力导向图，按 domain 着色，展示 relations |
| 知识审核 | 外部内容人工把关，确认后写入 |
| 聊天 | SSE 流式对话，记忆浮现，思考链折叠查看 |
| 配置 | 系统状态只读展示 |

---

## 配置 / Configuration

所有参数通过 `config.yaml`（首次运行由 `install.bat` 从 `config.example.yaml` 生成）。主要节点：

```yaml
weight_formula:    # 自定义标签权重公式
chunk:             # 长记忆分层切片参数
decay:             # 衰减曲线参数（含 domain_overrides）
retrieval:         # 混合检索参数（BM25 权重、recency gamma）
embedding:         # 向量化模型配置
cards / chains:    # 记忆卡片与对话链
surfacing:         # 浮现策略
knowledge:         # 知识引擎
persona:           # 对话风格锚点
```

配置优先级：环境变量（`REVERIE_*`）> `config.yaml` > 内置默认值。

---

## License

MIT
