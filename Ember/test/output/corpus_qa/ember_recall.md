# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic-v2` · 卡片 470 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 43.4% | 27.5% | 43.8% | 21/105 | 46/105 |
| 3 | 60.8% | 44.8% | 58.4% | 37/105 | 68/105 |
| 5 | 70.9% | 57.2% | 64.3% | 48/105 | 77/105 |
| 10 | 79.9% | 67.5% | 70.0% | 61/105 | 90/105 |
| 20 | 86.7% | 77.0% | 72.8% | 71/105 | 100/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 46.3% | 21.5% | 71.2% |
| open-domain | 25 | 45.6% | 26.0% | 65.1% |
| single-hop | 29 | 76.4% | 61.5% | 91.4% |
| temporal | 25 | 73.0% | 68.7% | 0.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 72.0% |
| mid 30k–80k | 50 | 73.1% |
| far >80k | 41 | 42.0% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 2/20 (10.0%) | 18/65 |
| 3 | 4/20 (20.0%) | 31/65 |
| 5 | 4/20 (20.0%) | 36/65 |
| 10 | 5/20 (25.0%) | 40/65 |
| 20 | 6/20 (30.0%) | 45/65 |

@k=3 通过：Q111 Q112 Q123 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q124

### combined < 0.5 @k=3（37）

- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q005` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q008` [multi-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q029` [single-hop/near] turn=0.00 kw=0.50 comb=0.25
- `Q031` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q034` [temporal/far] turn=0.17 kw=0.00 comb=0.25
- `Q039` [temporal/far] turn=0.00 kw=0.00 comb=0.12
- `Q043` [temporal/mid] turn=0.00 kw=0.00 comb=0.25
- `Q047` [temporal/mid] turn=0.00 kw=0.00 comb=0.25
- `Q055` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q056` [multi-hop/far] turn=0.00 kw=0.33 comb=0.17
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q059` [multi-hop/far] turn=0.20 kw=0.71 comb=0.46
- `Q060` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q066` [multi-hop/far] turn=0.00 kw=0.57 comb=0.29
- `Q068` [multi-hop/mid] turn=0.00 kw=0.25 comb=0.12
- `Q069` [multi-hop/far] turn=0.00 kw=0.20 comb=0.10
- `Q070` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q074` [multi-hop/far] turn=0.00 kw=0.55 comb=0.27
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q077` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q079` [multi-hop/far] turn=0.00 kw=0.86 comb=0.43
- `Q081` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q084` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.21 comb=0.11
- `Q089` [open-domain/far] turn=0.00 kw=0.62 comb=0.31
- `Q091` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q093` [open-domain/far] turn=0.00 kw=0.60 comb=0.30
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.33 kw=0.57 comb=0.45
- `Q099` [open-domain/far] turn=0.33 kw=0.50 comb=0.42
- `Q100` [open-domain/far] turn=0.00 kw=0.35 comb=0.18

---

## 近期优化标注（2026-09-12）

### compound 复合词子串分解（已落地，默认开）

`surfacing.compound_decompose_enabled: true`。df=0 的复合查询词（科幻电影/编程语言等）
拆成 df>0 的子串（科幻/编程…），修复「卡面只有子串、查询是整词」导致的漏召回。

- @20 combined：85.5% → **86.7%**；满分 70 → **71**（Q098 0→1.0 由「科幻电影→科幻」修复）

### 剩余 34 道未满分题（@20）的瓶颈定性

| 题型 | 数 | 主瓶颈 |
|---|---:|---|
| multi-hop | 16 | 多数 kw 已≈1.0 但 turn=0：抽象「往来/关系」题，关键词能命中但金标卡排不上来 |
| open-domain | 13 | 同上，题目本身抽象/宽泛（检索上限） |
| single-hop | 4 | Q002/Q018/Q029 摘要/标题信息丢失或指向不清 |
| temporal | 1 | Q034 月份跨度较宽 |

**关键诊断（决定 LLM 重排是否有用）**：对 kw=1.0 但 turn=0 的题抽查 8 道，
金标卡正文里**都含原始 quote**（内容没丢），但：
- 仅约 1/3 的金标卡落在 top-40~60（Q018@43 / Q029@23 / Q091@50,57）→ 扩大候选池 + 重排可救；
- 约 2/3 的金标卡连 top-60 都进不了（Q075/77/79/92/95 全 None）→ 是 query 抽象导致的
  **召回上限**，文本+向量都捞不到，LLM 重排无从排起。

结论：LLM 重排只对「金标卡已在 top-40~60 徘徊」的题有救（预期 +2~3 题），
对剩余 2/3 抽象题无效——瓶颈在召回阶段而非排序阶段。

### LLM listwise 重排（已落地，默认关）

探索路径：pointwise（无相对信号）→ listwise（LLM 排 index）→ 软融合（RRF 融合
LLM rank + 原始 rank）→ 喂 excerpt（而非 summary）。错题集 34 题实测：

| 输入 | 融合 | mean Δ | 满分 | improved | worse |
|---|---|---:|---:|---:|---:|
| summary | soft w=0.5 | +0.0525 | 4 | 13 | 7 |
| excerpt | soft w=0.5 | **+0.0959** | 5 | 14 | 6 |
| excerpt | hard | +0.0872 | 7 | 15 | 8 |

**关键发现**：evidence quote **265/265 (100%) 只存在于 excerpt，0% 在 summary**。
喂 summary 等于让 LLM 盲排；喂 excerpt（截断 300 字）收益近翻倍。

**最终配置**：`retrieval.llm_rerank.enabled: false`（默认关，可选开关）。
开启后：粗召回 top-60 → LLM listwise 排序 title+excerpt → 软融合
`fused = text_rrf + 0.5 * llm_rrf` → top-20。LLM 排序只扰动、不覆盖原始顺序。

**未消除的 6 题回归**（全集中在「往来/关系/抽象总结」类，评测 gold 本身模糊）：

```
Q070(−0.27) 沈砚与江澈的往来
Q089(−0.17) 除了科研还担忧什么
Q095(−0.17) 成长与收获
Q096(−0.14) 朋友往来互动
Q073(−0.10) 职业想法变化
Q087(−0.04) 主要社交关系（已无害）
```

这 6 题 LLM 语义排序与评测 quote 精确匹配根本冲突，不是重排算法能修；
提升它们的唯一路径是修题目/金标（让 gold 与语义相关一致），而非调检索。

