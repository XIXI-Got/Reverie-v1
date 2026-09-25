# 分支功能整理 — H4 完工清单

**日期**：2026-09-25  

## 处置

- `topic_mixer`：idle 用 `last_active` 或 `created`，不看 `updated`
- `network.py`：wander / spread / 联合路径闸关返回 200 + `mode: disabled`
- `maintenance.py`：`sleep.enabled` 关时 200 + disabled
- TestPage：当前无 wander/sleep 按钮（Network 页为入口；计划测试台按钮 N/A）

## 验收

| 项 | 结果 |
|----|------|
| `get_wander_candidates()` | **5**（lab 57 卡；>0） |
| recall @3 | **66.2%** |
| golden | 13/13 |

**Tag**：`branch-H4-20260925`（本地，未 push）
