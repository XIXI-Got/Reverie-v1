# 项目清理 — 完工清单（工单 C + D）

**分支**：`temp/fix-zero-hit`  
**填报日期**：2026-09-25  

---

## 工单 C — 数据目录清理

### 代码
- `core/utils.py`：`cleanup_stale_file_locks()`（孤儿/可重入 `.lock` 清理）
- `stores/card_store.py`：`CardStore.__init__` 启动时清理 `cards/` 下 stale lock
- `core/integrity.py`：integrity 日志 **5 MB** 轮转 → `.integrity_log.jsonl.1`（写入前；verify 不再 1MB 直接删）

### 磁盘（已执行）
- 删除 `core/buckets/dynamic/`、`archive/`、`permanent/`（`.md` 若有则迁至 `_retired_bucket_md/`）
- 删除 `core/buckets/**` 下全部 `*.lock`（验收 **0**）
- 删除 `frontend-style-backup/`、`backup/`（若存在）
- 旧桶 DB / `.engagement_stats.json`：本机已不存在则跳过

### 验收
| 项 | 结果 |
|----|------|
| `Get-ChildItem core/buckets -Recurse -Filter *.lock` | **0** |
| `dynamic/` / `archive/` / `permanent/` 不存在 | ✓ |
| `core/buckets/cards/*.json` 数量 | **214**（与工单 0 基线一致） |
| Golden 13/13 + Recall @3=66.2% | ✓ |

---

## 工单 D — 配置收敛

### 文件
- `config.ember.yaml`（顶注释 + 删桶段 + decay 收敛）
- `config.test1315.yaml`、`config.test1316.yaml`（同步删键）
- `core/utils.py` 内置 defaults 同步
- `routers/deps.py`：`GET /api/config` 的 decay 不再暴露 `threshold`

### 删除/收敛摘要
- 删：`matching`、`wikilink`、`scoring_weights`、`weight_formula`、`merge_threshold`、`memory.merge_at_write`、`dedup`
- `chunk` 仅留 `embedding_chunk_tokens`、`embedding_overlap`
- `dehydrator` 仅留 `base_url`（YAML 中）
- `decay`：去掉 `threshold`、`skip_startup_cycle`、`emotion_weights`、`domain_overrides`、`adaptive.*`、`auto_resolve_*`、`max_archive_per_cycle`；**`domain_multipliers` 提到顶层**
- `chains.surfacing_fuzzy_fallback` 删除

### 验收
| 项 | 结果 |
|----|------|
| `load_config()` | OK |
| `rg get\("(matching|wikilink|…|dedup)"` 生产代码 | **0** |
| Golden + Recall | 与基线一致 ✓ |

---

## 建议 commit / tag（不 push）

```text
cleanup(C): buckets data dir + stale lock cleanup + integrity log rotate
cleanup(D): retire bucket-era YAML keys and defaults
# 或合并为一个 cleanup(CD): …
git tag cleanup-CD-20260925
```

---

## 下一批：**E**（单独开，勿并行改 test/）

E1 git mv → E2 `!test/data/` → E3 删 `test/data-*-buckets/`（与 C 重叠处二选一，C 已未动 test 桶目录）→ **F** → **G**
