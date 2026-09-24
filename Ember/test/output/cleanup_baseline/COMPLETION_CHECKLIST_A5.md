# 项目清理 — 完工清单（工单 A5：删除旧桶引擎 + deps 瘦身）

**分支**：`temp/fix-zero-hit`  
**前置 Tag**：`cleanup-A4-done`  
**本工单 Tag**：`cleanup-A5-done`  
**计划文档**：`EXECUTION_PLAN_PROJECT_CLEANUP.md` §工单 A5  
**填报日期**：2026-09-25  

---

## 1. 删除的文件（git rm）

| 文件 | 说明 |
|------|------|
| `core/bucket_manager.py` | 旧桶主引擎（search / search_for_surfacing / create / decay 读写） |
| `core/decay_engine.py` | 旧桶衰减循环（与 `DecayManager` 无代码依赖，见计划附录 A） |
| `core/dedup_engine.py` | 旧桶去重 |
| `core/ingest_engine.py` | 旧桶摄入（REST `/ingest` 已在 A3/A4 删除） |
| `core/embedding_engine.py` | 旧桶向量库（`embeddings.db`）；全部改用 `ember_embedding.EmberEmbeddingStore` |
| `core/bucket_meta_index.py` | 旧桶元数据索引 |
| `core/name_writeback.py` | 旧桶命名回写 |
| `core/demo_seed.py` | demo 种子（路由已在 A3 删除） |
| `test/check_breath_path.py` | 旧 `/breath` 排障脚本，直接 import `BucketManager`，已无意义 |

## 2. 改为卡片轨的模块（保留文件、去桶）

| 文件 | 处置 |
|------|------|
| `routers/deps.py` | 移除旧引擎 import/构造/`ingest_engine`/`_embed_bucket_after_create`；`bind_integrity_stores(card_store, card_store.chains, memory_group_store)`；`TopicMixer(config, card_store=, ember_embedding=)`；`SleepEngine(config, card_store=, ember_embedding=)`；`ChatEngine(cfg, conversation_store, memory_service, impression_store=, cognitive_store=, ember_embedding=, surfacing_hub=)`；`_patch_config` / `_patch_embedding_enabled` 改用 `ember_embedding.reload_config(config)`；`_config_summary` 读 `ember_embedding.enabled` |
| `api.py` | deps import 精简；lifespan 仅 `card_decay.ensure_started()` + sleep/backfill scheduler；shutdown `ember_embedding.stop_write_worker()` |
| `core/chat_engine.py` | 构造函数去掉 `bucket_mgr/decay_engine/dehydrator/embedding_engine`；`execute_reindex(..., card_store=, ember_embedding=)`；`/query` 走 `active_memory_query(kw, config, ember_embedding=, limit=30)` |
| `core/reindex.py` | 仅保留 `reindex_card`；`execute_reindex(name, args, *, card_store, ember_embedding)` |
| `core/memory_query.py` | **计划为删除，实际改为瘦身重指向**（见 §5 偏差 1）：`active_memory_query(keyword, config, *, ember_embedding=None, limit=30)` → `search_cards_hybrid`；`format_query_results(..., match_mode="cards")` |
| `core/ref_resolver.py` | **计划为删除，实际瘦身**（§5 偏差 2）：仅保留 `REF_MENTION_RE` / `extract_ref_mentions` / `normalize_ref_slug`（`chain_surfacing` / `chat_engine` 仍在用） |
| `core/dehydrator.py` | 删除 DEHYDRATE/MERGE prompt、SQLite 缓存（`dehydration_cache.db`）、`dehydrate/merge/_api_*`；保留 `analyze/digest/run_contextualizer` |
| `core/sleep.py` | 旧 `SleepEngine`（桶聚类）替换为薄封装：`SleepEngine(config, *, card_store, ember_embedding).run_sleep(dry_run)` → `discover_sleep_bridges` |
| `core/integrity.py` | 删除桶 hash/record/verify；`bind_stores(card_store, chain_store, group_store)`；旧日志中 `bucket` 条目视为 `exists=True` 不再报缺失 |
| `core/audit_hooks.py` | 删除 `after_bucket_write/after_bucket_delete` |
| `core/decay_reload.py` | `apply_decay_hot_reload(config, updates, *, card_decay=None, buckets_dir=None)`；日志键仅 `card_engine` |
| `core/utils.py` | 删除桶专用工具（`generate_bucket_id/strip_wikilinks/sanitize_name/safe_path/clamp_score/split_content_by_semantic_boundaries/is_news_domain/tokenize_text/bucket_days_since/within_max_idle_days/recency_multiplier/fuse_scores/SimpleBM25/compute_bm25_scores*/compute_retrieval_scores*`）与 `load_config` 建桶目录逻辑；保留 `detect_text_language/get_recent_context_turns/augment_query_with_context` 等 |
| `core/surfacing_hub.py` | 注释去 `BucketManager` 引用 |
| `wander/topic_mixer.py` | `TopicMixer(config, *, card_store, ember_embedding)`；删 `_get_candidates_old` / sqlite3 / `use_old` 分支 |
| `wander/spreading_activation.py` | `activate(seed_ids, config, *, card_store, ember_embedding)` 仅卡片；删 `_edge_graph_by_id` / `_build_similarity_adj` |
| `wander/network_graph.py` | 删 `_load_legacy_relations_map` / `load_chain_memory_buckets` / `build_network_graph`；保留 `load_chain_network_sources`（`/api/memories` 用） |
| `routers/network.py` | 3× `sa.activate(..., card_store=, ember_embedding=)` |
| `routers/settings.py` | docstring 去 `DecayEngine` |
| `core/memory_service.py` | `sa_activate(ids, config, card_store=, ember_embedding=)` |
| `ember_store.py` | `TopicMixer(cfg, card_store=None, ember_embedding=...)`；`sa.activate(..., card_store=None, ember_embedding=...)`；顺带修复两处**预存 bug**（§5 偏差 5） |
| `ember_embedding.py` | 新增 `_apply_api_config(config)` / `reload_config(config)`（供 settings 热更新）；头注释去 `EmbeddingEngine` |

## 3. 护栏适配（计划 E3 的 Golden 部分提前到 A5）

| 文件 | 处置 |
|------|------|
| `test/golden_retrieval.json`（新增，Ember 内） | v2：原 `Reverie-v1/tests/golden_retrieval.json` 的 10 条桶种子转成卡片（title=name，summary/excerpt=content，topic_labels=tags+domain）+ 原 3 张卡；13 cases 方法改为 `card_match`(11) + `active_query`(2，走新的卡片版 `active_memory_query`) |
| `test/golden_regression.py` | 去 `BucketManager`；种子只写 `CardStore.save`；隔离目录 `test/data-golden-cards/` |
| `Reverie-v1/.gitignore` | +1 行 `Ember/test/data-golden-cards/`（与既有 `data-golden-buckets/` 同段） |

> 注：原计划把 golden JSON 放到 `test/data/`，但父 `.gitignore` 第 10 行 `data/` 会把它整目录忽略；本工单放在 `test/golden_retrieval.json`。**E1/E2 若要迁到 `test/data/`，需在 Ember `.gitignore` 里加 `!test/data/` 反忽略。**

## 4. 验收命令与结果

```text
# 附录 B 全量 rg（代码级，排除注释）
rg -n --type py -e "BucketManager|DecayEngine|IngestEngine|DedupEngine|EmbeddingEngine\b|bucket_meta_index|name_writeback|demo_seed|from bucket_manager|search_for_surfacing|_embed_bucket_after_create" api.py server.py ember_store.py ember_embedding.py core routers stores wander test
→ 仅 1 处 docstring（core/surfacing_hub.py:42 "same dict shape as legacy search_for_surfacing"），0 处代码引用

python -c "import api; import server"        → OK
python -m pyflakes（A5 触及文件）             → 无新增告警；`ember_store.py: undefined name 'EmotionalState'` 为 HEAD 预存（git stash 验证）

python test/golden_regression.py
→ 13/13 PASS（card_match 11 + active_query 2，全部卡片轨）

python test/run_ember_recall_eval.py --k 1,3,5,10,20 --out-name cleanup_A5
→ @1 50.0% / @3 66.2% / @5 74.4% / @10 84.4% / @20 93.2%；L1=104/105  → 与基线完全一致
→ 报告：test/output/corpus_qa/cleanup_A5.md

python api.py（实起）
→ GET /api/health 200 {"status":"ok"}；Startup integrity verify: ok；DecayManager card decay loop started + cycle complete {'checked': 214, 'scored': 66, 'below_threshold': 64}
→ GET /api/memories?limit=3 200；/api/network、/api/settings 401（需 token，属鉴权非回归）

进程内 smoke（临时脚本，已删）
→ sa.activate(2 seeds, card_store, ember_embedding) → ActivationResult 正常
→ sleep_engine.run_sleep(dry_run=True) → "Discovered 20 semantic bridges across 214 cards (131 with embeddings)"
→ topic_mixer.get_wander_candidates() → 0 条（原因：214 张卡 `updated` 全为今天，不满足 `wander.min_idle_days=3`；逻辑未改，见 §6-3）
```

## 5. 与计划的偏差（需审核知悉）

1. **`core/memory_query.py` 未删除**：`chat_engine` 的 `/query`（「查一下」命令）路径依赖它的 `parse_active_query_command / format_query_results`，改为卡片版重指向 `search_cards_hybrid`，而非删除。
2. **`core/ref_resolver.py` 未删除**：`chain_surfacing.py`、`chat_engine.py` 仍用 `extract_ref_mentions / normalize_ref_slug`（@ref 提及解析），只删了桶解析部分。
3. **`core/dehydrator.py` 只瘦身**：`analyze/digest/run_contextualizer` 仍被 `chat_engine` / `topic_slicer` 用；`dehydration_cache.db` 数据文件本工单未删 → **工单 C**。
4. **`test/check_breath_path.py` 删除**：计划把它归到 E1「散落脚本」，但它 import 已删模块无法运行，提前删除。
5. **`ember_store.py` 预存 bug 顺手修复**：`TopicMixer.__new__` 绕过构造（无 `card_store`/`_tabu`）；`sa.activate(..., ember_store=self)` 非法 kwarg。均在改签名时必须触及。
6. **Golden 适配提前**（E3 部分）：不做则护栏无法运行，见 §3。
7. **父 `.gitignore` +1 行**：D3「父目录保持原样」指目录结构；忽略规则需要跟上新测试目录。

## 6. 已知遗留（转后续工单）

1. `chains.surfacing_fuzzy_fallback` 配置键自 A1 起无消费者 → **工单 D**。
2. `core/buckets/`、`embeddings.db`、`dehydration_cache.db`、`test/data-golden-buckets/` 等数据文件 → **工单 C**。
3. **DecayManager 每轮 cycle 后 214 张卡 `updated` 全为当天**，导致 `TopicMixer` 的 `min_idle_days` 过滤永远为空 → 在 **A6** 处理 DecayManager 时一并确认（写分数时是否应改 `updated`）。
4. `core/lab_store.py` wipe 列表中的旧文件名、`core/snapshot.py` gitignore 模板里的 `.engagement_stats.json`：有意保留（用于清理旧数据/生成模板）。
5. 预存 pyflakes 噪音（`api.py`/`server.py` 未用 import、`ember_store.py: EmotionalState`）→ **工单 D/F** 顺手清。
6. MCP `trace` 仍为暂停占位（同 A2）。
