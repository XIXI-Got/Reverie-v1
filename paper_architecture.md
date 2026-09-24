# 从 Reverie 到 Ember：记忆系统架构演进

## 技术文档（非论文，开发者视角）

---

## 概述

Reverie 是初版长期记忆系统，以文件目录 + Markdown frontmatter 为核心。Ember 在保持兼容的前提下进行了全面重构，引入 Cognitive Store、多维检索管线、三级衰变模型和情感跟踪。

---

## 1. 存储层演进

### Reverie：文件桶

```
buckets/
  dynamic/
    健康/          ← 领域子目录
      xxxxxx.md    ← 单个记忆桶（frontmatter + body）
    出行/
    AI/
  permanent/
  feel/
```

**问题**：
- 桶跨领域合并后目录归属混乱
- `bucket_meta.db` 索引与文件不同步
- 无事务保证，写入中途崩溃可致损坏

### Ember：Cognitive Store

统一了三种存储接口：

```python
EventStore    # 事件日志（原始对话事件）
CardStore     # 摘要卡片（live card bridge 切片产物）
ChainStore    # 对话链（conversation → cards 的桥梁）
```

**优势**：
- SQLite 单文件（`ember_store.db`），支持事务
- Auto-slicing：live chat turns → summary cards，无需手动管理
- Memory scope：卡片可绑定 memory_group_id，实现对话组隔离

---

## 2. 检索层演进

### Reverie：单路 `/api/breath`

```
query → jieba 分词 → fuzzy 匹配 bucket_meta → 排序 → TOP_K
                                    ↓
                           [可选] vector 预筛 200 候选
```

### Ember：多路并行

```
query
  ├─ fuzzy match (jieba + IDF + fuzzywuzzy)
  ├─ vector search (DashScope text-embedding-v4)
  ├─ query expansion (LLM 生成 3 个变体查询)
  └─ LLM rerank (对候选集重排序)
       ↓
  加权合并 → final TOP_K
```

多路结果是去重合并的，同一 bucket 只保留最高分路径。

---

## 3. 衰变模型演进

### Reverie：单一指数衰变

```
score = importance * (activation_count ^ 0.3) * e^(-lambda * days)
```

lambda 为全局常数，不区分记忆类型。

### Ember：三级自适应衰变

**第一级：分类衰变曲线**

| 记忆类型 | 曲线 | 特点 |
|---------|------|------|
| 新闻资讯 | exponential（快速遗忘） | lambda=3.0 |
| 个人记忆 | time_weighted（情感加权） | 高 arousal 更持久 |
| 技术知识 | power_law（缓慢衰减） | lambda=0.4 |
| 观点讨论 | time_weighted | 中速 |

**第二级：Three-State（SRS 间隔复习）**

```
strong (>4 reviews, <7d) → lambda * 0.4
medium                     → lambda * 1.0
weak (>7d without review)  → lambda * 2.5
```

**第三级：自适应 lambda**
```
effective_lambda = base_lambda * domain * engagement * richness
```
- domain：从配置文件加载，不同领域不同衰减速度
- engagement：基于过去 30 天检索频率的动态比例
- richness：长文本记忆（>1500 字）衰减更慢

---

## 4. 上下文增强

### contextualize API

Reverie 每个记忆桶只存原始对话文本。Ember 增加了上下文摘要：

```
[context_window: 前 15 轮对话]
       ↓
  LLM 生成 context_blurb
  （例："林予安提到她住在耦园附近，周末常去西溪湿地骑车"）
       ↓
  embedding_text = context_blurb + turn_text
```

在模糊匹配中，`context_blurb` 作为搜索文本的一部分，提供了语义锚点。

---

## 5. 情感跟踪

### 5 维情绪向量

每次 `create_memory` 触发 dehydration 分析：

| 维度 | 范围 | 含义 |
|------|------|------|
| valence | 0-1 | 正面/负面 |
| arousal | 0-1 | 兴奋/平静 |
| dominance | 0-1 | 掌控感 |
| certainty | 0-1 | 确定感 |
| social_orientation | 0-1 | 社交倾向 |

**检索时的作用**：情绪向量影响衰变权重。高 arousal 的记忆衰减更慢。

---

## 6. 索引管理与清理

### 问题

`bucket_meta.db` 在多次测试后累积 2000+ 条幽灵记录（文件已删但索引未清），导致检索性能退化。

### 解决方案

1. **启动自检**：`BucketManager.__init__` 比较 `_iter_bucket_file_paths` 的文件数和 `meta_index.row_count()`
2. **自动重建**：超出 1.5 倍时触发 `meta_index.rebuild()`
3. **测试清理**：`POST /api/memories/purge` — `os.walk` 递归删 .md + 重建空索引

---

## 7. 性能优化

| 优化项 | 改动 | 效果 |
|-------|------|------|
| 跳过启动 decay | `skip_startup_cycle: true` | 5min → 30s |
| 跳过启动 dedup | `run_on_startup: false` | 消除 O(n) 扫描 |
| integrity log 截断 | >1MB 自动清空 | 消除 verify_all 耗时 |
| 并发注入 | ThreadPoolExecutor(4) | 38min → 8-10min（待实装） |
| 切片批处理 | 多 chunk 合并 LLM 调用 | N 次 → 1 次（待实装） |

---

## 8. 配置对照

### config.ember.yaml 关键节点

```yaml
decay:
  skip_startup_cycle: true          # 跳过启动衰减
  adaptive:                          # 自适应 lambda
    domain_multipliers: ...
  three_state:                       # SRS 间隔复习
    enabled: true

matching:
  fuzzy_threshold: 50               # jieba 模糊阈值
  min_score: 0.15                   # 最低置信分
  content_anchor_enabled: false     # 陷阱抑制（测试关闭）

retrieval:
  query_expansion:
    enabled: false                  # QE（按需开启）
  llm_rerank:
    enabled: false                  # 重排（按需开启）

dedup:
  run_on_startup: false             # 跳过启动去重
```

---

*架构详细文档见 Ember/ 目录下的模块注释。评测数据见 paper_ember_zh.md / paper_ember_en.md。*