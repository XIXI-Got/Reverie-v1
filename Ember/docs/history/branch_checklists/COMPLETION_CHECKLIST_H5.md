# 分支功能整理 — H5 完工清单

**日期**：2026-09-25  

## 处置

- `persona.enabled`：vault style-profile / sample-preview；`import_conversation`；`persona_analyzer.get_group_style_profile`
- `cognitive.enabled`：`deps` 关时 `ember_store=None`；`memories`/`vault`/`emerge` 已 `if ember_store`
- 前端：`ImportMemoryPanel` 闸关隐藏人格校准勾选与 `PersonaCalibrationLab`
- 文档：`docs/COGNITIVE_TRACK.md`；`CHORE_LIST` 合并后续项

## 验收

| 项 | 结果 |
|----|------|
| recall @3 | **66.2%** |
| golden | 13/13 |
| `npm run build` | OK |

**Tag**：`branch-H5-20260925`（本地，未 push）
