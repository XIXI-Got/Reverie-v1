# 分支功能整理 — H3 完工清单

**日期**：2026-09-25  

## 处置

- YAML：`projects` / `cognitive` / `persona` / `wander` / `sleep` 总闸；删除 `retrieval.concept_expand` / `retrieval.llm_rerank`
- 退役：`core/concept_expand.py`、`core/llm_rerank.py`；`card_surfacing` 仅 hybrid 一次
- `projects.enabled`：`api.py` 条件注册、`server.py` 条件 `file_*`、`chat_engine` 项目注入
- `deps.py`：`features` 块、无 LLMReranker；`MemoryService` 无 reranker
- 前端：`listProjects` 404 静默；Chat 项目列表随 `features.projects`

## 验收

| 项 | 结果 |
|----|------|
| `rg concept_expand\|llm_rerank\|ListwiseReranker`（排除 docs、test/_scratch） | **0**（生产代码） |
| `import api, server` | OK |
| golden 13/13 | OK |
| recall @3 | **66.2%** |
| `npm run build` | OK |

**Tag**：`branch-H3-20260925`（本地，未 push）
