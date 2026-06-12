# Reverie — Phase X Schema & Configuration Specification

> **Phase 0 产物（纯设计阶段）**  
> 本文档是后续所有 Phase X 改造阶段的**单一真相源 (Single Source of Truth)**。  
> **严禁** 在未更新本文件的情况下修改 frontmatter 结构或权重公式。  
> 最后更新：2026-05-29 (Phase 7 最终章完成：检索优化 BM25+cosine 融合 + recency + context-aware；Phase 6 外部知识/新闻通道 /ingest + news 独立 decay + 排除；... Phase 0 设计基石)

---

## 1. 版本历史 / Version History

| 版本 | 日期 | 说明 |
|------|------|------|
| v1 (legacy) | 2026-04 | 初始生产版本，见 `INTERNALS.md` + `BEHAVIOR_SPEC.md` |
| **x-1.0** (Phase X) | 2026-05-29 | **当前规范**：规范化字段、提取公式参数、引入 chunk 支持、明确验证规则；Phase 2 落地长记忆分层；Phase 3 增加 context_buffer 自动唤起 + context_peek 工具；Phase 4 新增 topic_mixer + wander() 向量漫游（随机话题混合）；Phase 5 完成 dream→recall + sleep 纯向量聚类；**Phase 6** 新增 /ingest + news 独立 decay(0.15) + 排除 recall/sleep/浮现；**Phase 7（最终章）** 检索优化：BM25+cosine 混合加权融合 + 时间激活因子 + 上下文感知 query 增强（config: retrieval.*） |

- 新创建的桶 **必须** 写入 `schema_version: "x-1.0"`
- 旧桶由未来迁移工具 (Phase 2+) 按本 schema 升级
- Validator 必须同时支持 v1（宽松模式）和 x-1.0（严格模式）

---

## 2. 完整 Frontmatter 字段集合 (x-1.0)

所有字段均为小写蛇形（snake_case）或布尔/数字。

### 2.1 核心身份 (Core Identity)

| 字段 | 类型 | 必需 (x-1.0) | 约束 | 语义 | 示例 |
|------|------|--------------|------|------|------|
| `id` | string | 是 | 12 位小写十六进制 `[0-9a-f]{12}` | 短 UUID，文件系统友好 | `a1b2c3d4e5f6` |
| `name` | string | 是 | 1~80 字符，UTF-8 | 人类可读标题（Obsidian 友好） | `实习 offer 获得后的复杂心情` |
| `schema_version` | string | 是 | 精确 `"x-1.0"` | 本 schema 版本标记 | `x-1.0` |
| `type` | string | 是 | enum: `dynamic`, `permanent`, `feel`, `archived`, `chunk` | 桶类型（`chunk` 为 Phase X 新增） | `dynamic` |

### 2.2 分类与内容元数据 (Classification & Content Meta)

| 字段 | 类型 | 必需 | 约束 | 语义 |
|------|------|------|------|------|
| `domain` | list<string> | 是* | 0~5 项，每项 1~20 字符；`feel` 可为空 | 主题域（一级+二级），受控词表见下 |
| `tags` | list<string> | 是 | 0~20 项，每项 1~30 字符 | 关键词标签（自动+人工） |
| `language` | string | 否 | `zh-CN`, `en`, `mixed`, `ja` 等 | 主要语言（供 chunking / embedding 优化） |
| `token_count` | integer | 否 | >= 0 | 正文近似 token 数（LLM 估算） |

* `feel` 类型 domain 必须为空列表 `[]`

### 2.3 情感坐标 (Russell Valence/Arousal)

| 字段 | 类型 | 必需 | 约束 | 语义 |
|------|------|------|------|------|
| `valence` | float | 是 | [0.0, 1.0] | 效价（愉悦度），0=极负，1=极正 |
| `arousal` | float | 是 | [0.0, 1.0] | 唤醒度（激活强度），0=平静，1=激烈 |
| `model_valence` | float | 否 | [0.0, 1.0] | 模型独立感受（仅 feel 写入时填充） |

### 2.4 生命周期与状态 (Lifecycle & Flags)

| 字段 | 类型 | 必需 | 约束 | 语义 |
|------|------|------|------|------|
| `created` | string | 是 | ISO-8601 (带时区) | 创建时间 |
| `last_active` | string | 是 | ISO-8601 >= created | 最后激活（touch / 检索命中）时间 |
| `last_decay` | string | 否 | ISO-8601 | 最近一次 decay 引擎处理时间 |
| `activation_count` | number | 是 | >= 0（支持浮点涟漪） | 被激活/召回次数（含时间涟漪增量） |
| `importance` | integer | 是 | 1~10 | 基础重要度（pinned/protected 强制 10） |
| `resolved` | boolean | 是 | - | 是否已解决/沉底（影响衰减因子） |
| `digested` | boolean | 是 | - | 是否已被写 feel 消化（加速淡化） |
| `pinned` | boolean | 否 | - | 钉选（永不衰减，score=999，importance=10） |
| `protected` | boolean | 否 | - | 受保护（等价 pinned，v1 遗留字段） |

### 2.5 Phase X 新增：Chunk 与关系 (Chunk & Relations) — 重点

| 字段 | 类型 | 必需 | 约束 | 语义 |
|------|------|------|------|------|
| `parent_id` | string | 否* | 12位 id 或 null | 父桶 ID（chunk 类型必须有；普通桶可指向来源） |
| `chunk_index` | integer | 否* | >=0 | 在父桶中的分块序号（0-based） |
| `chunk_count` | integer | 否 | >=1 | 若为父桶，声明总 chunk 数 |
| `relations` | list<string> | 否 | id 列表 | 显式关联的其他桶 ID（双链解析结果、相似记忆等） |

* 当 `type == "chunk"` 时，`parent_id` 和 `chunk_index` **必须** 存在且有效。

### 2.6 来源与 Provenance (可选，推荐)

| 字段 | 类型 | 必需 | 语义 |
|------|------|------|------|
| `source` | string | 否 | `claude-mcp`, `import:claude-json`, `import:chatgpt`, `manual`, `grow`, `dream` |
| `source_ref` | string | 否 | 原始对话 ID / 文件哈希 / 消息 ID |
| `ref` | string | 否 | 可引用短标识（如 `love-letter`）；对话中 `ref:love-letter` 精确拉取此记忆 |

### 2.7 Phase 1 新增：维度评分体系 (Custom Scores / 五维) —— 本阶段核心

支持对每条记忆打**五维 0~1 评分**（非 tags），用于检索排序加成、浮现优先级调整、个性化过滤。话题标签使用 frontmatter 顶层的 `domain` / `tags`；待办与可行动性另建体系，**不再**写入 `custom_scores`。

在 YAML frontmatter 中以嵌套字典存储（支持部分字段缺失，读取时补默认）：

```yaml
custom_scores:
  interest: 0.85       # 兴趣强度 [0.0, 1.0]
  inspiration: 0.60    # 主动讨论 / 浮现灵感意愿（取代旧字段 want_to_discuss）
  openness: 0.75       # 个人相关 / 开放关联度（取代旧字段 personal_relevance）
  certainty: 0.90      # 确定性 / 置信度
  novelty: 0.70        # 新颖度 / 信息新鲜感
  source_type: "llm-reflect"  # human | llm | llm-reflect | imported | system | legacy
```

**x-1.0 强制要求**：
- 新创建的桶 **必须** 包含 `custom_scores` 字典（五维 + `source_type`，缺失字段由运行时补默认）。
- 迁移工具负责为旧桶补全，并映射已废弃键（见下）。

**字段默认值（迁移脚本 & create 时未提供时使用）**：
- 五维 float：`0.5`
- `source_type`：`"legacy"`

**已废弃键（读取时自动映射，新写入勿用）**：

| 旧键 (Phase 1 初版) | 现行键 | 说明 |
|---------------------|--------|------|
| `want_to_discuss` | `inspiration` | 主动讨论意愿 |
| `personal_relevance` | `openness` | 个人相关度 |
| `actionability` | — | 已移出 custom_scores，待办体系单独维护 |
| `domain_tags` | — | 使用顶层 `domain` / `tags` |

**约束**（validator 应检查）：
- 五维 float ∈ [0.0, 1.0]
- `source_type` 在白名单内（宽松模式允许未知值）
- 知识桶等可附加扩展键（如 `confidence`, `category`），不参与五维权重公式

---

## 3. 受控词表（Domain 一级分类，建议）

一级推荐（可扩展）：
- 日常、生活、家庭、社交、感情、工作、求职、学习、编程、阅读、娱乐、运动、健康、心理、自省、偏好、身份、旅行、其他

`feel` 专用：`沉淀物`（子目录名）

---

## 4. Config.yaml 完整结构（Phase X 重点新增）

```yaml
# === 传输与基础 ===
transport: "stdio"          # stdio | streamable-http
log_level: "INFO"
buckets_dir: ""             # 空则使用 ./buckets

# === 合并策略 ===
merge_threshold: 75         # 0-100，相似度 > 此值则合并

# === 权重公式参数（Phase X 提取，单一配置点）===
weight_formula:
  version: "ebinghaus-v2-x1"
  # 基础衰减
  decay_lambda: 0.05                    # e^(-λ×days)
  activation_power: 0.3                 # activation_count ** power
  # 短/长期分离
  short_term_cutoff_days: 3.0
  short_term_time_ratio: 0.7
  long_term_emotion_ratio: 0.7
  # 新鲜度加成 (1.0 + exp(-hours / half_life))
  freshness_half_life_hours: 36.0
  # 状态惩罚
  resolved_penalty: 0.05
  digested_penalty: 0.02
  # 紧迫加成
  urgency_arousal_threshold: 0.7
  urgency_multiplier: 1.5
  # 特殊类型固定分
  pinned_score: 999.0
  permanent_score: 999.0
  feel_score: 50.0
  # 未来可扩展：custom_formula: "..." (安全 eval 白名单)

# === 衰减引擎参数 ===
decay:
  lambda: 0.05                  # 兼容旧字段，Phase X 后可移除
  threshold: 0.3                # 低于此分归档
  check_interval_hours: 24
  emotion_weights:
    base: 1.0
    arousal_boost: 0.8
  max_archive_per_cycle: 50     # Phase X 新增：单轮最多归档数量（保护）
  auto_resolve_days: 30
  auto_resolve_importance_max: 4
  # Phase 6 新增：域名专属衰减参数（news 作为外部知识应更快淡化）
  domain_overrides:
    news:
      lambda: 0.15

# === Chunk 参数（Phase X 新增核心；Phase 2 扩展）===
chunk:
  enabled: true
  max_chars: 1500                 # Phase 2: 内容长度超此值时按 \n\n > 句号/换行 切分为多个 chunk 独立桶
  adjacent_window: 1              # Phase 2: breath(include_adjacent_chunks) 拉取前后各 N 个同 parent 的 chunk
  # grow() / import 时使用的切分策略
  strategy: "semantic_paragraph"  # Phase 2 默认；兼容 llm_semantic | fixed_token | sentence
  max_tokens_per_chunk: 800
  overlap_tokens: 80
  min_tokens_for_digest: 30     # 短于此走快速路径
  max_chunks_per_grow: 6
  # embedding 专用分块（长文本向量检索优化）
  embedding_chunk_tokens: 512
  embedding_overlap: 64

# === Phase 3: 对话上下文自动唤起 ===
# server 内存滚动 buffer，每 K 轮自动 internal breath，context_peek 暴露给 Claude（可选）
context_buffer:
  window_size: 5
  trigger_every: 3

# === Phase 4: 随机话题混合（向量漫游）===
# topic_mixer 从 embeddings 筛选闲置高兴趣记忆，softmax+noise 合成向量检索
wander:
  min_interest: 0.3
  min_idle_days: 3
  sample_size: 5
  noise_sigma: 0.01
  min_cosine: 0.55

# === Phase 5: 睡眠模式（后台记忆聚类 + 意外连接发现，纯向量零 LLM）===
sleep:
  cluster_threshold: 0.75          # 同簇内最低余弦相似度（阈值近邻聚类，无需预设 K）
  cross_cluster_threshold: 0.70    # 跨簇“意外但相关”连接的最低相似度
  min_cluster_size: 2              # 最小有效簇成员数
  max_connections_per_run: 20      # 单次 sleep 最多写入的新 relations 数

# === 检索权重（逐步向 weight_formula 迁移）===
scoring_weights:
  topic_relevance: 4.0
  emotion_resonance: 2.0
  time_proximity: 1.5
  importance: 1.0

# === 其他（保持兼容）===
matching:
  fuzzy_threshold: 50
  max_results: 5

dehydration: { ... }
embedding: { ... }
wikilink: { ... }
```

**设计原则**：
- 所有**可调公式常数**必须出现在 `weight_formula` 下，代码中**禁止硬编码**（Phase 1+ 强制）。
- `chunk` 节直接驱动 `dehydrator.digest()` 和 `embedding_engine` 的分块逻辑。

---

## 5. 验证规则（形式化，Validator 必须实现）

1. **ID 格式**：`^[0-9a-f]{12}$`
2. **数值范围**：valence/arousal ∈ [0,1]，importance ∈ [1,10]
3. **时间序**：created ≤ last_active ≤ now（允许小误差 < 5min）
4. **列表非空**：domain/tags 的字符串元素 strip 后长度 ≥1
5. **互斥/强制**：
   - `type == "feel"` ⇒ `domain == []` 且 `pinned == false`
   - `pinned == true or protected == true` ⇒ `importance == 10`
   - `type == "chunk"` ⇒ `parent_id` 存在且为合法 id，`chunk_index` >= 0
6. **枚举**：type、language、source 必须在白名单
7. **Schema 版本**：x-1.0 桶必须有 `schema_version`
8. **Config 校验**：所有 weight_formula 键存在，数值 >0，ratio ∈ (0,1) 等

Validator 输出：通过 / 失败 + 详细字段错误。

---

## 6. 示例 Bucket 文件（已通过 validator）

位于 `docs/examples/buckets/`：

- `example_dynamic_x1.md` — 普通动态记忆（含新 chunk 字段预留）
- `example_feel_x1.md` — feel 类型
- `example_chunk_x1.md` — chunk 类型（演示 parent_id）

（内容见对应文件，均使用 x-1.0 规范）

---

## 7. 迁移与兼容性说明（给后续 Phase）

- **Phase 1 已交付**：`bucket_manager.py` 支持 `custom_scores` 读写 + schema_version；`migrate_v1.py` 扫描旧桶、补全 custom_scores 默认值、写入 schema_version: x-1.0，支持 --dry-run
- Phase 2（Chunk 落地）：已完成基于 chunk.max_chars 的语义段落切分、独立文件存储、parent_id/chunk_index/chunk_count + dehydrator.enabled 旁路 + breath 相邻 chunk 拉取（含测试）
- Phase 3+：完整公式引擎从 `weight_formula` 读取所有参数（包括 custom_tag_weights），移除剩余硬编码
- 旧桶升级由 `migrate_v1.py`（可重复运行幂等）负责，未来可扩展支持更多字段回填

---

## 8. 记忆 v2：对话链 + 话题索引 (chain-v1 / topic-index-v1)

> 2026-06 重构：话题桶改为**索引**（指针），叙事实体存放在**对话链** JSON 中。

### 8.1 存储布局

```
buckets/
  chains/{chain_id}.json     # 对话链实体（节点按时序）
  topics/{slug}.json         # 话题索引（仅指针，不存正文）
  dynamic/...                # 遗留 x-1.0 桶（迁移后归档）
  archive/legacy-fragments/  # v2 迁移前的碎片 .md
```

### 8.2 对话链 `chain-v1` (`chains/*.json`)

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | string | 12 位链 ID |
| `schema_version` | string | `"chain-v1"` |
| `title` | string | 链标题 |
| `summary` | string | 叙事摘要（浮现默认展示） |
| `created` / `updated` | ISO-8601 | 时间戳 |
| `nodes` | list | 有序节点（`index` 从 1 起） |

**节点字段**：`index`, `topics[]`, `content`, `valence`, `arousal`, `importance`；可选 `legacy_bucket_id`, `source_round`。

### 8.3 话题索引 `topic-index-v1` (`topics/*.json`)

| 字段 | 类型 | 说明 |
|------|------|------|
| `name` | string | 话题名（如「情书事件」） |
| `ref` | string | 稳定引用 slug（如 `love-letter`） |
| `pointers` | list | `{chain_id, node_start, node_end, label}` |

示例：`情书事件` → `{chain_id: "7", node_start: 1, node_end: 4}`

### 8.4 浮现逻辑

- **叙事模式**（默认）：触发话题/ref 时，拉取指针范围内**完整链片段**（含摘要 + 时序节点）。
- **细节模式**：用户追问「怎么解」「暗号」「具体」等 → 在范围内**精准匹配节点**。
- **提取排序**（`chains.extraction_sort`）：
  - `timeline`（默认）：跨链、跨话题节点按 `source_round` / 对话轮次**全局排序**，每条保留 `[链ID·节点N]` 标记。
  - `by_topic`：按话题桶分组返回（旧行为）。
- **会话接续**（`chains.continuity_*`）：记录上轮浮现的链锚点；短句/「继续」类消息或弱匹配时，自动向前/向后延伸相邻节点；检索 query 拼接最近 N 轮对话。
- **主动查询**（`/api/query`，聊天 `/query 词` / `查一下 词`）：扫描链节点+记忆标题，返回列表；**不改变**自动浮现。
- **探寻匹配**（`memory_match.default_mode`）：`fuzzy` 子串模糊 / `exact` 精确；可选 `semantic_associations` 向量补充。
- 配置：`chains.enabled`, `chains.extraction_sort`, `chains.continuity_enabled`, `surfacing.use_session_context`
- API：`GET/PATCH /api/chains/settings`；配置页可切换排序模式

### 8.5 迁移

```bash
python migrate_to_chains_v2.py          # dry-run
python migrate_to_chains_v2.py --apply
```

---

## 9. 记忆 v3：记忆卡片 + 语义标签 (memory-card-v1 / label-index-v1)

> 2026-06：由 LLM（`deepseek-v4-pro`）对**整条对话链**一次性切片；v2 粗粒度 `topics/*.json` 归档，由卡片 `title` + `topic_labels` 取代。

### 9.1 存储布局

```
buckets/
  chains/{chain_id}.json       # 对话链（唯一正文源）
  cards/{card_id}.json       # 记忆卡片（切片元数据 + excerpt）
  labels/{slug}.json         # 语义标签 → card_id 列表
  topics/_archive_v2/        # v2 话题索引归档（不再参与浮现）
```

### 9.2 记忆卡片 `memory-card-v1`

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | string | 12 位卡片 ID |
| `chain_id` | string | 所属链 |
| `segment_group` | string | 同一长话题的卡片链组（如 `{chain_id}:love-letter`） |
| `segment_index` / `segment_total` | int | 组内序号 / 总数 |
| `prev_card_id` / `next_card_id` | string? | 首尾相接的卡片链 |
| `node_start` / `node_end` | int | 节点范围（互斥、无空洞） |
| `node_order` | int[] | 浮现顺序 |
| `timeline_order` | int | 全局时间序（通常 = node_start） |
| `title` | string | 语义标题（取代旧桶名） |
| `summary` | string | 「之前聊过关于…」 |
| `excerpt` | string | 链上节点正文截取 |
| `topic_labels` | string[] | 自由生成的语义标签（一张卡可多个） |
| `category` | string | `个人记忆` / `技术知识` / `观点讨论` / `未分类`（仅卡片级大类） |
| `aliases` | string[] | 搜索别名 |
| `ref` | string? | 可选稳定引用 |
| `beats` | list? | 可选因果/转折注记 |

**节点 `topics[]`**：语义标签，用于理解顺序与因果；**不是**大类。

### 9.3 浮现拉取

- 轻拉：命中卡 + `cards.adjacent_pull` 张相邻卡（默认各 1）
- 重拉：`cards.full_chain_on_strong_match` 时沿 `segment_group` 拉起整条卡片链
- `未分类` 卡同样保留 `timeline_order`，参与时间链

### 9.4 迁移

```bash
python migrate_to_cards_v3.py --chain 5d3fab0b80ad          # dry-run
python migrate_to_cards_v3.py --chain 5d3fab0b80ad --apply
```

规则文档：`docs/topic_slicing_rules.md`

---

## 附录：v1 → x-1.0 字段映射

| v1 字段 | x-1.0 变化 |
|---------|------------|
| `type` | 新增 `chunk` |
| (无) | 新增 `schema_version`, `parent_id`, `chunk_*`, `relations`, `source`, `token_count`, `language`, `last_decay`, `model_valence`, `custom_scores` (Phase 1 五维) |
| `custom_scores.want_to_discuss` | 重命名为 `inspiration`（读取时自动映射） |
| `custom_scores.personal_relevance` | 重命名为 `openness`（读取时自动映射） |
| `custom_scores.actionability` / `domain_tags` | 已移出 custom_scores；分别由待办体系与顶层 `domain`/`tags` 承担 |
| `protected` | 明确保留（与 pinned 等价） |
