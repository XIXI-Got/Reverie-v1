# 探索-8：DeepSeek Harness 选型对比评估素材

> 2026-08-15 ｜ 客观数据来自本会话实测；最终判断为人工项

## 一、客观对比数据（本会话实测）

| 维度 | Ember 作 MCP server（DSH 接入） | 本地裸奔（Ember API :1315 + Vite :1314） |
|---|---|---|
| 记忆写入→检索闭环 | hold 后 emerge 立即可见（权重 0.60 命中），hold≈1.75s / emerge≈0.2s（explore8_mcp_summary.json） | 需在 UI 对话后手动触发检索/看面板 |
| 工具覆盖 | 13 个 MCP 工具：emerge/breath/hold/grow/trace/pulse/recall/tick + file_list/read/write/mkdir/restore | 前端 UI + REST 端点（无统一工具面） |
| 文件操作 | file_write→changelog 自动记录（版本日志联动） | 需项目模式对话驱动 agent 工具 |
| 调试脚本化 | 任意语言 MCP 客户端可驱动（本会话 Python 客户端自检 PASS） | REST + SSE 手写客户端 |
| 与 LLM 宿主集成 | DSH 会话可直接挂 Ember MCP，agent 边聊边调记忆 | 独立 UI，需人工切换 |
| 启动成本 | `python server.py`（stdio/http 双模式，REVERIE_TRANSPORT 切换） | start.bat 双进程（API+UI） |

## 二、形态确认（2026-08-15 结论）

- **DSH = 纯壳、多工具、轻主体**：每窗口一个 agent preset（工具/技能按 preset 裁剪），与 TEST_PLAN 原判断一致
- Ember 本就是 FastMCP server（server.py，emerge/hold/trace/pulse/recall/tick），本次补 5 个文件工具 + `__main__` transport 支持（stdio/streamable-http），mcp==1.27.1 钉住约束满足
- 关键自检 PASS：hold→emerge 检索闭环、文件工具读写→changelog、13 工具清单

## 三、待人工判断项

1. **调试效率**：DSH 会话内直接驱动 Ember MCP vs 本地 UI 手点——哪个更快定位"记忆没生效/检索不对"类问题
2. **记忆可视化**：Vite UI 的记忆/衰减面板 vs MCP 文本返回（pulse/emerge）——排障体验
3. **日常使用场景**：DSH 作为主对话壳挂 Ember 记忆 vs 保持 Ember 独立 UI——长期使用倾向
4. **SSE/流式**：Ember chat 是 SSE 流式，MCP 工具是请求-响应——对"边聊边记忆"体验的影响

## 四、本会话踩坑记录（供选型参考）

- MCP stdio 客户端在沙盒受限环境需要子进程管道权限（本会话用 streamable-http 绕开）
- PowerShell 中文请求体 GBK 变 ??????（测试方法论教训，与选型无关）
- embedding 启用后首次启动向量合并偶发不生效，重启后正常（待观察）
