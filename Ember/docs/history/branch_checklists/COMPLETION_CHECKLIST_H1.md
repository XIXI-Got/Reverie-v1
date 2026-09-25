# 分支功能整理 — H1 复核清单

**日期**：2026-09-25  
**决策**：§0.2 D1–D9 按「建议」列执行（维护者未另勾备选）

## rg 证据摘要

| 行 | 结论 |
|----|------|
| S4 实验框架 | `api.py` 曾注册 `experiments.router`；`chat_engine` 三处 `agent_experiment` 分派；`file_workspace` 种子 template → H2 清除 |
| S3 项目模式 | `chat_engine` 使用 `file_workspace` + `reindex`；`project_store` 经 `sanitize_project_id` → **保留** |
| S8 冲突 UI | 前端调 `/api/conflicts/report`、`/api/facts/confirm`；后端无路由 → H2 退役前端 |
| S9 desktop-widget | 仅 tracked 6 文件 + node_modules gitignore → H2 `git mv` 至父仓 |
| persona | `topic_mode` → `get_group_style_profile`；`import_conversation._maybe_attach_style_profile` → H5 一闸 |

**验收**：表与 rg 一致；H1 无代码 commit。
