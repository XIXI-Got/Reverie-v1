# 项目清理 — 完工清单（工单 E）

**分支**：`temp/fix-zero-hit`  
**填报日期**：2026-09-25  

---

## E1 — `test/` 分层

| 目录 | 内容 |
|------|------|
| `test/eval/` | golden / recall / corpus QA / memory_lab / qa_score / recall_k / score_pipeline |
| `test/data/` | golden_retrieval、qa*、corpus/、marks/、prompts/ 等 |
| `test/tools/` | inject / import_topic / annotate / backfill / svg_to_png |
| `test/_scratch/` | 一次性脚本 + `README.md` |
| `test/docs/` | HANDOFF、TEST_PLAN 等 |

- 路径：`test/_paths.py`（`DATA_DIR` / `OUTPUT_DIR` / …）
- `routers/lab.py` 提示 → `python test/eval/memory_lab.py serve`

### 验收
| 项 | 结果 |
|----|------|
| `python test/eval/golden_regression.py` | **13/13** |
| `python test/eval/run_ember_recall_eval.py … --out-name cleanup_E1` | **@3 combined=66.2%**，L1 **104/105** |

---

## E2 — 脱离父目录

- 新建 `Ember/.gitignore`（含 **`!test/data/`**）
- 修复 `test/tools/*` 路径；`inspect_golden_store.py` 改读 `DATA_DIR`
- `DEV_PORTS.md` 去掉硬编码父仓路径名

### 验收
| 项 | 结果 |
|----|------|
| `rg Reverie-v1`（排除本 cleanup 计划与 `docs/history/**`） | **0** |

---

## E3 — 去桶数据目录

已删除：`test/data-*-buckets/`（corpus-qa / golden / p02probe / t710 / test）

### 验收
| 项 | 结果 |
|----|------|
| `rg bucket_mgr\|BucketManager` `test/eval` + `test/tools` | **0** |
| Golden + Recall | 与基线一致 ✓ |

---

## 建议 commit / tag（不 push）

```text
cleanup(E): test layout eval/data/tools, Ember .gitignore, drop test bucket dirs
git tag cleanup-E-20260925
```

---

## 下一批：**F** → **G**
