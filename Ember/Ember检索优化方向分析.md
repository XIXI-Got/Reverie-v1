# Ember 检索算法精细优化方向分析

> 基于对现有代码（`embedding_engine.py` / `ember_embedding.py` / `bucket_manager.hybrid_search` / `utils.SimpleBM25` / `memory_match.py` / `llm_rerank.py` / `query_expansion.py` / `memory_query.py` / `config.ember.yaml`）的逐行核查，
> 结合前沿检索研究（混合融合、RRF、Cross-Encoder 重排、Contextual Retrieval、会话查询改写等）得出。
> 按"投入产出比"分为 P0（基础设施，先做）→ P1（精度）→ P2（场景化）→ P3（评测体系，是一切"精细调整"的前提）。

---

## 0. 现状快照

当前检索栈是一条"手工双通道混合"管线：

```
查询 ──┬─ 词法通道：jieba 分词 + SimpleBM25（max 归一化到 [0,1]）
       └─ 语义通道：dashscope text-embedding-v4，SQLite 存向量，Python 暴力线性扫描余弦
       → fuse = 0.3·BM25 + 0.7·cosine → × recency(1+exp(-0.1·days)) → 排序
       → （可选，默认关）LLM 逐条二分类重排 → （可选，默认开）Spreading Activation 合并分数
```

关键参数现状：`bm25_weight=0.3`、`recency_gamma=0.1`、向量阈值两套（surfacing `min_cosine=0.8` vs query `semantic_min_cosine=0.55`）、`llm_rerank.enabled=false`、`query_expansion.enabled=false`、`chunking.mode=baseline`（contextual 配置骨架已存在但未启用）。

**核心结论：当前架构方向正确（混合检索+重排+图扩展已经是正确路线），但每一层都留了"低垂的果实"——主要问题不在选型，而在实现细节与参数校准。**

---

## 1. P0：基础设施优化（投入小、收益立竿见影）

### 1.1 向量检索向量化：Python 逐条扫描 → numpy 全矩阵 / ANN
- **现状**：`embedding_engine.search_by_vector`（L517-548）和 `ember_embedding.search_by_vector`（L445-485）每次查询把 SQLite 全表逐行 `json.loads` 后用**纯 Python 循环**算余弦，O(N×D) 且每行一次 JSON 解析。几千条记忆时每次查询毫秒级到几十毫秒，且 `hybrid_search` 内部**调用两次**（预筛 top_k=80 + 正式 top_k=100）。
- **优化**：启动时把全部向量一次性加载为 `float32` 矩阵（L2 归一化后），一次 `matrix @ qvec` 完成全库打分（numpy 批量点积比 Python 循环快 50-100 倍，本项目规模无需 ANN）；若记忆量级到 10 万+，再上 `hnswlib`/`usearch`/`faiss`。
- **收益**：检索延迟降一个数量级，且自然消除 1.5 的 top_k 截断问题（全量打分不再需要 `top_k=max(100, len(candidates))`）。

### 1.2 向量归一化 + 索引/查询文本对齐
- **现状**：API 向量未 L2 归一化，每次查询重复算模长；且**索引侧与查询侧文本不一致**：
  - 索引侧：bucket 用 `meta.embedding_text`（LLM 精炼版）建向量，且有 `text[:512]` 的**字符级**截断；
  - 查询侧兜底：`memory_query._vector_search`（L411-417）对 `body[:800]` 找不到向量时用 `body[:400]` **现生成**向量——同一对象两个不同向量版本，`[:512]` vs `[:400]` vs `[:800]` 三处截断互相矛盾。
- **优化**：(a) 落库时统一 `v = v/‖v‖`，检索时点积即余弦；(b) 定义唯一的"索引文本"函数（embedding_text 或 `title+domain+content[:N]`），查询兜底也走同一函数，彻底消除不对称。
- **收益**：一致性修复后语义通道召回率提升通常最明显，因为目前大量桶的向量是"首 400 字符"与"LLM 精炼文本"两种分布的混合。

### 1.3 融合函数改造：固定加权 → RRF（或校准后的加权）
- **现状**：`fuse_scores = 0.3·BM25 + 0.7·cosine`（utils L868-873）。**量纲不匹配**：BM25 被 `SimpleBM25.get_scores` 按本查询最高分 max 归一化（相对分，最强文档=1、其余被压近 0），cosine 是绝对分——0.3/0.7 权重实际不可控。这正是业界反复强调的"加权融合陷阱"。
- **优化**：改用 **RRF（倒数排名融合）**：`score = Σ 1/(k + rank_i)`，天然免归一化、对阈值鲁棒，是当前文献共识的首选融合；或保留加权但把 BM25 改为 sigmoid 校准的绝对分（`1/(1+exp(-(bm25-μ)/σ))`）。
- **收益**：融合稳定性大幅提升，`bm25_weight` 参数从"不可解释"变为"可标定"。

### 1.4 BM25 语料每次重建 → 复用/倒排
- **现状**：`compute_bm25_scores`（utils L975-991）**每次查询**对全部候选桶重新分词、重建 Counter、算 IDF。候选几千桶时这是隐藏的大头开销。
- **优化**：桶内容变化频率低 → 缓存分词结果（`(bucket_id, tokens)` LRU + 版本号失效）；或直接用 SQLite FTS5 建倒排（BM25 内置），增量更新。
- **收益**：配合 1.1，检索端到端从"百毫秒级"降到"个位数毫秒级"。

### 1.5 融合后的 recency 乘法改为加法/领域感知
- **现状**：`retrieval_score = fused × (1+exp(-0.1·days))`（utils L1036-1038）——**乘性 boost ∈ [1,2]**。副作用：一条与查询弱相关的"昨天记忆"能压过"高度相关的一年前记忆"，对回忆型查询（"我们当时怎么说的"）直接造成漏检。
- **优化**：改乘性为**加性小权重**（`fused + w_rec·recency`，w_rec≈0.05-0.1），或按查询意图切换（见 3.1）；且 recency 参数应联动现有 `decay.domain_mode`（news 快衰减、技术知识 power-law），而不是全领域统一 gamma=0.1。
- **收益**：消除"新鲜度污染相关性"的系统性偏差。

---

## 2. P1：精度优化（检索质量的主战场）

### 2.1 引入 Cross-Encoder 重排（最高性价比的一步）
- **现状**：`llm_rerank.py` 是 LLM 逐条二分类（pointwise relevant/confidence），默认关闭，且输入仅 title 40 字 + summary 120 字——信息量不足、成本高、无相对排序信号。
- **优化**：在 LLM 重排**之前**加一层 cross-encoder：`bge-reranker-v2-m3`（本地小模型）或 API reranker，对召回 Top-50 精排。文献共识：hybrid + cross-encoder 是 RAG 默认精度基线，比纯 LLM 重排便宜 1-2 个数量级且 nDCG 更高。
- **收益**：直接抬高 top-5 精度；LLM 重排只保留给最终 10 条做质量把关。

### 2.2 LLM 重排改造：pointwise → listwise + 更短输出 + 分数融合
- **现状**：每个候选独立判断 relevant+confidence（无相对比较）；输出 JSON 长文本；`rerank_score` **直接替换**检索序（原始 hybrid 分数被丢弃，L159-162）。
- **优化**：
  (a) 改为 **listwise**：一次输入全部候选 id+摘要，要求 LLM 只输出排序后的 id 列表（RankGPT 风格），token 消耗减半以上；
  (b) 输入摘要放宽到 200-300 字（当前 120 字常截断关键句）；
  (c) 结果与检索分数**加权融合**（如 `0.7·llm + 0.3·retrieval`）而不是替换，失败时静默回退保留原序（当前已回退，保持）；
  (d) 缓存：相同 `(query, candidate_id_set)` 不重复调用。
- **收益**：重排精度与成本双改善，且失败模式更安全。

### 2.3 查询改写替代上下文拼接（对话场景的核心优化）
- **现状**：`augment_query_with_context`（utils L884-904）把最近 3 轮**直接字符串拼接**进查询。拼接历史会同时污染两个通道：BM25 会命中历史话题词、向量方向被历史稀释。这是多轮检索的经典反面做法。
- **优化**：复用项目已有的 LLM 通道（dehydrator/deepseek）做 **查询改写**（ReToP 式：把"那后来呢？""他叫什么？"改写为含上下文的自包含查询，且保留专名原词）；把 `query_expansion.enabled=false` 的模块改造为"改写 + 同义扩展"二合一（当前它只做同义扩展，且默认关闭）。改写失败 → 回退到原查询 + 多查询（Multi-Query）并行召回。
- **收益**：对省略句/指代句（"那他呢"）的召回是数量级改善；这是多轮对话检索文献（CQR/ReToP）公认的第一优先优化。

### 2.4 把 embedding_text 正式升级为 Contextual Retrieval
- **现状**：`meta.embedding_text` 已是"LLM 精炼实体密集文本"，方向正确但内容取决于写入时的提示词；`chunking.contextual` 配置骨架（`contextualizer_model: deepseek-chat`）存在但 `mode: baseline` 未启用。
- **优化**：索引时按 Anthropic Contextual Retrieval 范式生成**带上下文说明的嵌入文本**（"这条记忆是关于 X 的，发生在 Y 时期，涉及人物 Z…" + 原文），并启用 contextual 模式；查询侧不变。
- **收益**：文献报告检索失败率约降 35%（加重排约 49%），对"回忆型"记忆库尤其适配（记忆本身就是上下文依赖的）。

### 2.5 阈值体系统一与校准
- **现状**：同一系统内有三套互不一致的阈值：`surfacing.min_cosine=0.8`、`memory_match.semantic_min_cosine=0.55`、`vector_primary_search` 默认 0.8 / `cosine_bypass=0.85`（调用方传 0.85，函数默认 0.70）、`hybrid_search` floor=0.01。
- **优化**：统一为一个"检索阈值表"（按 item_type/用途分档），并用 3.2 的评估集对每档做阈值扫描（PR 曲线取最优）；min_cosine=0.55 对 text-embedding-v4 明显偏低（该模型相关对多在 0.7+），是噪声来源之一。
- **收益**：去掉"拍脑袋阈值"带来的漏检/噪声，参数全部可解释。

### 2.6 消除"单桶单向量"的长文本信息损失
- **现状**：长记忆桶（几千字）被压缩为一个向量（首 512 字符或 LLM 精炼文本），后半段内容检索不到；`chunk` 配置（semantic_paragraph, max 1500 字符）只用于聊天上下文切块，未用于检索索引。
- **优化**：**分块多向量 + 父文档返回**：桶内按语义段落切块，每块一个向量（复用已有 chunk 逻辑），命中任意块 → 返回整桶/命中断落（Parent Document Retriever 模式）；或对关键段落用 Late Chunking 思路整体编码后按句池化。若想低成本起步：为长桶生成**章节级摘要向量**（RAPTOR 思路的最小版）。
- **收益**：长对话归档、导入文档类记忆的深层内容可被检索到。

---

## 3. P2：场景化优化（记忆库特有的差异化）

### 3.1 意图路由 × 检索参数联动
- **现状**：`surfacing.query_patterns` 已手工定义 continuation / retrospective / detail / emotion_intent 等意图，但**只影响触发，不影响检索策略**——所有意图共用同一套 alpha/gamma/阈值。
- **优化**：意图 → 检索策略映射表：
  - `retrospective`（回忆型）→ recency 权重压到 0、向量权重↑、min_cosine↑、启用 HyDE；
  - `continuation`（"然后呢"）→ 跳过检索，直接用 chain 上下文（现有 continuity 逻辑）；
  - `detail`（"具体细节/原文"）→ 走分块检索 + 返回原文段落；
  - `emotion_intent` → 提高 emotion_resonance 维度权重（`scoring_weights.emotion_resonance=2.0` 已有，但只作用于老 `search()`）。
  意图识别可逐步从正则升级为轻量 LLM 分类（与 2.3 的改写同一次调用，省成本）。
- **收益**：把"一个检索算法服务所有问题"变成"四五个针对性小管线"，正是分场景最优方案的核心思想。

### 3.2 图检索强化：Spreading Activation 从"分数合并"到"扩展阶段"
- **现状**：`spreading_activation`（enabled，seed=5，hops=3）与检索分数**直接合并**（`sa_merge`），可能把图上"相邻但不相关"的节点拉进结果；network_graph 的 similarity 边 floor=0.55。
- **优化**：改为**两阶段**：检索（hybrid+重排）先出 top-k 确定性结果 → 图激活只做**扩展**（补充"被遗漏但强关联"的节点，标注 `source: graph` 单列展示），不污染主排序；长期可把实体（人物/地点/时间线）显式节点化，对"当时/那次/和谁"类问题走图查询——这是 GraphRAG 家族在记忆场景的落地形态。
- **收益**：主排序更干净，同时保留联想能力。

### 3.3 HyDE 对回忆型问题
- **现状**：无。回忆型查询（"我们之前聊过一个关于XX的想法…"）与记忆的措辞差距大，直接向量检索常漏。
- **优化**：对 retrospective 意图，先用 LLM 生成"假设的记忆片段"（HyDE），用假设片段做向量检索再与原文检索合并。
- **收益**：回忆型查询召回显著提升，成本仅一次短生成。

### 3.4 会话状态记忆（最近对话的快速通道）
- **现状**：最近几轮对话既在 chain 里又在 bucket 里，检索时与一年前的记忆同场竞争。
- **优化**：独立的"工作记忆层"（最近 N 轮，纯时间排序 + 轻量匹配，不走重检索），只有当工作记忆层答不上时才降级到全库检索——对应认知科学里工作记忆/长时记忆的两级结构，也是 RAG 实践中"freshness tier"的形态。

---

## 4. P3：评测体系（"精细调整"的前提，建议第一步就搭）

**现状问题：所有参数（0.3 / 0.1 / 0.55 / 0.8 / 0.15 / 28）都无评估数据支撑，任何"精细调整"都是盲调。**

1. **检索日志**：记录每次检索的 `query、改写后查询、各通道得分、融合得分、重排前后顺序、最终被模型采用/用户正反馈的条目`。这是零成本的金矿。
2. **离线评估集**：从历史对话中人工标注 50-100 条"查询 → 相关记忆 id"（覆盖四种意图类型），脚本化跑 `Recall@k / nDCG@10 / MRR`。`experiments/` 目录与 `experiment_runner.py` 可复用。
3. **参数 A/B**：以上评估集支撑后，对 P0-P2 的每个改动（RRF、阈值、alpha、recency 方式）做离线对比再上线；`config.ember.yaml` 每个值都应有"为什么是这个数"的记录。
4. **回归护栏**：评估集纳入测试（`test/` 目录），改动检索代码不通过评估即报警。

---

## 5. 建议实施顺序（按投入产出比）

| 顺序 | 优化 | 预期收益 | 改动量 | 对应报告结论 |
|------|------|---------|--------|-------------|
| **第 1 步** | P3 检索日志 + 20 条评估集（半天） | 让后续一切调整可度量 | 小 | 评估目标决定选型 |
| **第 2 步** | 1.1 numpy 全矩阵 + 1.2 归一化/文本对齐 + 1.4 BM25 缓存 | 延迟↓90%，召回一致性修复 | 中 | 索引结构与匹配信号 |
| **第 3 步** | 1.3 融合改 RRF + 1.5 recency 改加性 + 2.5 阈值统一 | 排序稳定性 + 去新鲜度偏差 | 小 | 融合与校准是混合检索核心 |
| **第 4 步** | 2.3 查询改写（替代拼接）+ 3.1 意图路由 | 对话检索最大单项提升 | 中 | 多轮对话场景：改写+会话上下文 |
| **第 5 步** | 2.1 cross-encoder 重排 + 2.2 LLM listwise 改造 | top-5 精度显著提升 | 中 | RAG 默认基线 = hybrid+rerank |
| **第 6 步** | 2.4 Contextual Retrieval + 2.6 分块多向量 | 索引期质量与长文覆盖 | 中 | 索引期上下文增强 + 层级索引 |
| **第 7 步** | 3.2 图两阶段 + 3.3 HyDE + 3.4 工作记忆层 | 场景化体验 | 大 | GraphRAG 多跳/联想 + 两级记忆 |

---

## 6. 一句话总结

现有代码的**架构选型是对的**（混合检索、融合、重排、图激活、衰减引擎都已具备），差距主要在三个层面：
1. **工程细节**（Python 暴力余弦、每次重建 BM25、文本不对称、量纲不匹配的加权融合）——低成本高回报；
2. **场景适配**（对话改写缺失、意图与检索参数脱钩、新鲜度污染相关性）——决定对话体验；
3. **评测闭环**（没有评估集，所有参数不可解释）——决定"精细调整"能否持续。

按第 5 节的顺序落地，每一步都有明确的度量标准，不会越调越乱。
