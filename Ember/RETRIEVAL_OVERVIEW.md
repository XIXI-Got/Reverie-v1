# Ember 检索系统概览：主要内容 / 检索链路 / 检索方案

> 发布前整理材料。三条线：① Ember 是什么 ② 当前检索链路（代码级） ③ 一路试过的检索方案（含取舍结论）。

---

## 一、Ember 是什么

Ember 是一个**个人 AI 长期记忆系统**（由 Reverie 迁移重构而来），核心是「把对话变成可检索的长期记忆，并在需要时精确捞回」。

模块全景（`Ember/`）：

| 层 | 模块 | 职责 |
|---|---|---|
| 摄入 | `ingest_engine.py` `import_conversation.py` `import_batch.py` | 对话导入 → 切片（`topic_slicer.py`）→ 卡片化 |
| 存储 | `stores/card_store.py` `chain_store.py` `topic_index.py` | 卡片 / 链 / 话题索引 |
| **检索** | `core/card_surfacing.py` `memory_match.py` `memory_query.py` | 混合检索（文本 IDF + 向量） |
| 向量 | `embedding_engine.py` `ember_embedding.py` | 嵌入生成与向量召回 |
| 排序 | `llm_rerank.py` `concept_expand.py` `query_expansion.py` | LLM 重排 / 概念扩展 / 查询扩展（默认关） |
| 记忆生命周期 | `decay_engine.py` `dedup_engine.py` `subjective_time.py` | 衰减 / 去重 / 主观时间 |
| 情感人格 | `persona_*.py` `agent_experiment.py` | 人格画像 + 情感共振 |
| 服务 | `api.py` `server.py` `routers/` | REST 服务 |
| 前端 | `frontend/` | UI |
| **评测** | `test/`（125 题 QA + LoCoMo 风格评分） | 检索质量离线评测 |

---

## 二、当前检索链路（代码级）

主入口 `core/card_surfacing.py::search_cards_hybrid`，默认走 `_search_hybrid_once`：

```
query
 ├─ [可选] concept_expand：LLM 抽取「实体类别词」→ RRF 融合
 ├─ [可选] llm_rerank：扩池 listwise 重排 → soft RRF 融合
 └─ _search_hybrid_once
      ├─ 时间索引预筛（_time_filter_cards：月份/时间范围意图收窄候选）
      ├─ 文本通道：matching_cards → _score_card（IDF 打分）
      ├─ 向量通道：embedding.search_by_text（qwen3.7，兜底召回）
      ├─ 融合：emb_fusion = text_or_avg
      └─ boost：importance / recency（默认权重 0）
```

### 2.1 文本通道（`_score_card`，主信号）

打分 = 标题 + 正文 + 格式 + 排除，纯频度驱动、可复现：

1. **分词**：`tokenize = pos`（jieba 词性过滤，保留实词）。
2. **DF 统计**：`_SubstrDF` —— **子串匹配统计**（与评分 `kw in searchable` 同口径），不再是 jieba 词统计。
3. **IDF**：`idf_formula = classic`，标题词 `×10`、正文词 `×5`。
4. **标题**：整体子串命中 +40；逐词 IDF×10。
5. **正文**（检索面 = title+summary+excerpt+labels+aliases）：逐词 IDF×5 + 整体子串 +20。
6. **软归一化**：`text_norm_mode = soft, k=100`（`raw/(raw+k)`），防单关键词命中打满 1.0。
7. **格式/地点**：日期/时间/数字/地名固定加分（不进 IDF，防 df≈0 格式词虚高）。
8. **复合词子串分解**：`compound_decompose_enabled`（整体 df=0 的长复合词 → df>0 的子词，如「科幻电影→科幻」）。
9. **主体锚定**：`subject_anchor_enabled, ratio=0.3`（高频实体词如「年糕/沈砚」限权，抑制无关卡）。
10. **排除意图**：`exclusion_enabled`（「除了 X」→ X 出现在标题的卡降权，精判不伤混题卡）。
11. **人称/中文数字归一化**：`normalize_person_refs` / `normalize_cn_number`。

### 2.2 向量通道（兜底召回）

- 模型 `qwen3.7-text-embedding`（dashscope），已修 512 字符截断 bug。
- `emb_min_cosine=0.0`（全召回，交给融合定序），`emb_fallback_weight=0.3`。
- 文本未命中的卡，向量按 `余弦×0.3` 降权补位，排在文本命中卡之后。

### 2.3 融合（`emb_fusion = text_or_avg`）

- 文本已命中的卡：`text > vec` 取 text（强文本不被弱向量拉低），否则取 `(text+vec)/2`。
- 文本未命中的卡：向量兜底降权召回。
- 其余可选模式：`fallback` / `max` / `weighted`。

### 2.4 当前开关状态（`config.ember.yaml`）

| 开关 | 状态 | 说明 |
|---|---|---|
| `retrieval.query_expansion.enabled` | false | 同义扩展 |
| `retrieval.concept_expand.enabled` | false | LLM 实体类别词抽取 |
| `retrieval.llm_rerank.enabled` | false | LLM listwise 重排 |
| `surfacing.emb_summary_split` | false | 摘要分句 max-pool |
| `surfacing.subject_anchor_enabled` | true | 主体锚定 |
| `surfacing.compound_decompose_enabled` | true | 复合词子串分解 |
| `surfacing.time_index_enabled` | true | 时间索引预筛 |
| `surfacing.exclusion_enabled` | true | 排除意图 |
| `memory_match.use_static_associations` | true | 同义关联（父母→爸妈等） |

---

## 三、一路试过的检索方案（含结论）

### 3.1 向量与嵌入

| 方案 | 结论 |
|---|---|
| text-embedding-v4（2048 维）→ qwen3.7-text-embedding（2560 维） | 换模型 + 提维度扩大向量覆盖，已落地 qwen3.7 |
| 修 `EmberEmbeddingStore` 512 字符截断 bug（丢 ~85% body） | 已落地，召回显著改善 |
| 摘要分句取 max（`emb_summary_split`） | **负收益 ?1~2pt**，默认关，代码保留 |

### 3.2 卡片粒度

| 方案 | 结论 |
|---|---|
| 粗卡 470 张 | 召回高、精度低 |
| 话题级细切 939 卡 | 精度↑ |
| 轮次级切片 1512 卡（≤3000 字直接正文检索，不生成 title/summary） | **@8000 字轮次召回 77.6%，精度 100%**，逐轮正文检索反超粗切 |
| 一卡一主题（57→279 卡） | **负收益 ?27pt**，弃 |

### 3.3 文本打分

| 方案 | 结论 |
|---|---|
| DF 从 jieba 词统计 → **子串匹配统计**（与评分同口径） | 已落地（Scheme A） |
| `tokenize=pos` 词性过滤 | 已落地，去虚词碎片 |
| 稀有正文词爆炸式加权（idf_body_mult） | 已落地 |
| 软归一化曲线（soft, k=100） | 已落地，防单关键词 1.0 |
| 复合词子串分解 | 已落地，救回 Q098 等，需 stopword 过滤防 Q095 回归 |
| 主体锚定 | 已落地，sweep 定 ratio=0.3 |
| 排除/否定逻辑 | 已落地，精判（X 在标题才降权） |
| 时间索引预筛 | 已落地 |
| bigram | 已落地，func filter |

### 3.4 LLM 参与检索（重点结论）

| 方案 | 结论 |
|---|---|
| QueryExpander（同义扩展） | 有效，用于 query expansion |
| HyDE / Query2Doc（生成假设答案再检索） | **答案泄露**（LLM 思维惯性猜中 gold 答案），弃 |
| RAG-Fusion（多查询生成） | 同 query expansion |
| concept expansion（实体类别词抽取） | 实体题受益、关系题受损（人名被泛化）；最终改「只输出类别词」并保留为开关，净收益有限 |
| LLM 重排 pointwise | 负收益/无效 |
| LLM 重排 listwise + soft RRF 融合 + 喂 excerpt | 喂 excerpt 显著改善（+0.096），但仍有抽象题回归；**默认关，保留开关** |

**核心结论**：LLM 在检索里的正确位置是 **query expansion（查询意图扩展）**，不是 **rerank（重排）**——后者语义判断与「精确 quote 匹配」的评测标准冲突，难以稳定增益。

### 3.5 评测体系

- 125 题 LoCoMo 风格：`question + evidence(quote) + category + window_chars`。
- 评分 `qa_score.py`：`combined = 0.5×turn + 0.5×keyword`（非 association）；temporal 题 `0.5×turn + 0.5×time`（天命中 1.0 / 月命中 0.5）。
- 关键洞察：**「轮次召回」才是精度关键**，不是「卡片召回」；粗筛天花板 + 轮次细筛的分层策略。
- 已知边界：开放域/抽象题（总结式答案）无法用字符级 `turn+keyword` 客观判分，需单独定出题+评分标准（见 `QA_FACT_DEDUP_PLAN.md`）。
