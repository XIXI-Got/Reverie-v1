# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic-v2` · 卡片 363 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 35.8% | 22.1% | 34.8% | 21/105 | 38/105 |
| 3 | 56.0% | 41.6% | 52.7% | 39/105 | 58/105 |
| 5 | 63.2% | 48.4% | 59.4% | 44/105 | 69/105 |
| 10 | 72.6% | 57.7% | 68.9% | 52/105 | 84/105 |
| 20 | 80.3% | 67.4% | 75.1% | 59/105 | 88/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 39.7% | 14.4% | 65.0% |
| open-domain | 25 | 34.2% | 16.0% | 52.3% |
| single-hop | 29 | 73.0% | 62.1% | 83.9% |
| temporal | 25 | 75.0% | 72.0% | 4.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 63.7% |
| mid 30k–80k | 50 | 73.4% |
| far >80k | 41 | 32.1% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 0/20 (0.0%) | 6/65 |
| 3 | 1/20 (5.0%) | 16/65 |
| 5 | 1/20 (5.0%) | 20/65 |
| 10 | 4/20 (20.0%) | 32/65 |
| 20 | 5/20 (25.0%) | 37/65 |

@k=3 通过：Q112
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q111 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q123 Q124 Q125

### combined < 0.5 @k=3（47）

- `Q001` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q008` [multi-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q009` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q014` [single-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q027` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q029` [single-hop/near] turn=0.00 kw=0.00 comb=0.00
- `Q030` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q047` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q049` [temporal/mid] turn=0.00 kw=1.00 comb=0.00
- `Q052` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q056` [multi-hop/far] turn=0.33 kw=0.50 comb=0.42
- `Q057` [multi-hop/far] turn=0.00 kw=0.25 comb=0.12
- `Q058` [multi-hop/far] turn=0.00 kw=0.33 comb=0.17
- `Q059` [multi-hop/far] turn=0.00 kw=0.43 comb=0.21
- `Q060` [multi-hop/far] turn=0.00 kw=0.25 comb=0.12
- `Q061` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q062` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q063` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q064` [multi-hop/mid] turn=0.00 kw=0.62 comb=0.31
- `Q067` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q068` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q069` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q070` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q074` [multi-hop/far] turn=0.00 kw=0.64 comb=0.32
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q079` [multi-hop/far] turn=0.00 kw=0.57 comb=0.29
- `Q082` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q083` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q084` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q089` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q090` [open-domain/far] turn=0.00 kw=0.25 comb=0.12
- `Q091` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q092` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q093` [open-domain/far] turn=0.00 kw=0.20 comb=0.10
- `Q094` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.00 kw=0.43 comb=0.21
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.33 kw=0.50 comb=0.42
- `Q100` [open-domain/far] turn=0.00 kw=0.29 comb=0.15
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
