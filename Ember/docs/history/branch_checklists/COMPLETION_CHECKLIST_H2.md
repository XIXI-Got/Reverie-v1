# 分支功能整理 — H2 完工清单

**日期**：2026-09-25  

## 处置

- `desktop-widget/` → 父仓 `Reverie-v1/desktop-widget/`；`.gitignore` 改为 `desktop-widget/node_modules/`
- 退役：`agent_experiment.py`、`experiment_runner.py`、`routers/experiments.py`、`experiments/_template.md`
- 前端冲突确认：`ConflictConfirmPanel`、`ConflictReportPanel`、相关 API 与 Chat 入口
- `CHORE_LIST.md` 增加冲突 UI 待重做条目

## 验收

| 项 | 结果 |
|----|------|
| `rg desktop-widget\|3080`（排除本计划 md） | Ember 内 **0** |
| `rg ConflictConfirm\|conflicts/report` frontend | **0** |
| `rg agent_experiment\|experiment_runner\|/api/experiments` 生产代码 | **0** |
| `import api, server` | OK |
| `npm run build` | OK |

**Tag**：`branch-H2-20260925`（本地，未 push）
