# 项目清理 — 完工清单（工单 F）

**分支**：`temp/fix-zero-hit`  
**填报日期**：2026-09-25  

---

## 文档归档

| 目标 | 文件 |
|------|------|
| `docs/history/` | `EXECUTION_PLAN*.md`（10 份，不含进行中的 `EXECUTION_PLAN_PROJECT_CLEANUP.md`） |
| `docs/research/` | `ANALYSIS_SUMMARY_SENTENCE_SPLIT.md`、`DESIGN_EXCLUSION_NEGATION.md`、`Ember检索优化方向分析.md`、`前沿检索算法分场景最优方案报告.md` |
| `docs/plans/` | `QA_FACT_DEDUP_PLAN.md` |

## 根目录活文档（保留）

- `RETRIEVAL_OVERVIEW.md`
- `CHORE_LIST.md`（已删 breath→emerge 待办，新增 A6 卡片归档备注）
- `DEV_PORTS.md`
- `EXECUTION_PLAN_PROJECT_CLEANUP.md`（全部工单收尾后再迁入 `docs/history/`）

### 验收
| 项 | 结果 |
|----|------|
| 根目录 `.md` 仅上述 + 子项目 README 等 | ✓ |

---

## 建议 commit / tag（不 push）

```text
cleanup(F): archive execution plans and research docs
git tag cleanup-F-20260925
```
