# 项目模式 · 沙盒文件 · 实验运行器

> 版本：v1 · 2026-08-13  
> 范围：Ember 核心之上扩展，不另起记忆存储。  
> 原则：实验运行器只调用 Ember API，不在核心里再开一套库。

---

## 现状（已有）

```
Ember（核心记忆系统）
  ├── 记忆操作（breath / hold / trace / grow）
  ├── 记忆存储（卡片/链 JSON 每次读盘）
  ├── 检索（关键词 + 语义向量）
  └── 对话隔离（memory_group_id + conversation.memory_scope）
```

并行但未接到聊天 UI 的轴：桶层 `project_id`（MCP/Agent 用）。  
设置里的「项目模式」目前只是占位文案。

---

## 目标结构

```
Ember
  ├── 记忆操作 / 存储 / 检索     ← 保持
  ├── [新] 项目模式
  │     - 对话绑定 project_id
  │     - 检索/写入不过界
  ├── [新] FileWorkspace
  │     - 受控 list / read / write / mkdir
  │     - 写前快照 + 变更日志
  │     - 白名单目录（沙盒根）
  └── [新] ExperimentRunner      ← 测试台，不进记忆热路径
        - 实验定义解析
        - 多轮对话执行
        - 时间点采样（衰减）
        - 评估器（召回 / 幻觉 / 成本）
        - 人工判断断点
```

---

## P1 · 项目模式 + FileWorkspace（下一刀）

**项目模式**

| 项 | 做法 |
|----|------|
| 对话字段 | `mode: chat \| project`，可选 `project_id` |
| 隔离 | 项目模式下 breath/hold/切片只看该 `project_id`；与记忆组并存，组=人/来源，项目=工作区 |
| UI | 替换设置里的占位：切换聊天 / 项目，绑定或新建项目 |
| 写入 | live 卡、hold 打上同一 `project_id` |

**FileWorkspace**

| 项 | 做法 |
|----|------|
| 根目录 | 仅 `buckets/projects/{project_id}/workspace/` |
| 工具 | `file_list` / `file_read` / `file_write` / `file_mkdir`，挂现有 `_run_tool_loop` |
| 禁止 | `..`、绝对路径、符号链接逃出、shell |
| 白名单 | 扩展名 txt/md/json/csv/yaml；体积上限 |
| 快照 | 写入前拷到 `buckets/projects/{id}/snapshots/{ts}/` |
| 日志 | `buckets/projects/{id}/changelog.jsonl` |
| UI | 聊天里用现有工具卡片展示读写 |

验收：项目 A 读不到 B 的文件或记忆；写文件可从快照回滚一条。

---

## P2 · 最小 ExperimentRunner

实验运行器是**记忆系统的测试台**，通过 HTTP/内部 API 驱动 Ember，不复制存储。

第一期只做：

1. 实验定义（YAML/JSON）：场景、轮数、绑定的 group/project、是否开衰减  
2. 多轮执行：按脚本发用户句，收助手回复与 tool/timing  
3. 记录：耗时、token、是否命中指定记忆、截断与否  
4. 人工断点：一轮结束可暂停，等人点继续  

产出：`buckets/derived/experiments/{run_id}/` 下的 transcript + summary.json。

---

## P3 · 评估与衰减采样（可后做）

- 按模拟时间推进 decay，在 t0/t1/tN 采样召回  
- 评估器：召回率、无关注入（幻觉代理）、成本（token/时延）  
- 简单报告页或 markdown 汇总  

---

## 明确不做（本期）

- 给模型任意执行 shell / 改仓库源码  
- 在 ExperimentRunner 里再实现一套卡片存储  
- 手改 JSON 后自动重算 embedding（可另开工单）  
- 把实验运行器做成用户日常聊天功能  

---

## 建议顺序

1. 项目模式 + FileWorkspace  
2. 最小 ExperimentRunner（多轮 + 耗时/命中日志 + 人工暂停）  
3. 衰减采样与评估器  
