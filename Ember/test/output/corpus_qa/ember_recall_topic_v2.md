# Ember 检索评测（沈砚语料）

检索器：`CardSurfacing.matching_cards`
记忆库：`f:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic-v2` · 卡片 363 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 39.5% | 23.1% | 55.9% | 19/105 | 43/105 |
| 3 | 56.3% | 37.1% | 75.5% | 28/105 | 63/105 |
| 5 | 61.1% | 42.5% | 79.8% | 34/105 | 66/105 |
| 10 | 68.8% | 52.2% | 85.4% | 43/105 | 76/105 |
| 20 | 74.7% | 58.9% | 90.5% | 52/105 | 83/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 45.6% | 20.0% | 71.2% |
| open-domain | 25 | 40.6% | 19.2% | 62.1% |
| single-hop | 29 | 66.1% | 50.0% | 82.2% |
| temporal | 25 | 71.9% | 58.0% | 85.7% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 64.3% |
| mid 30k–80k | 50 | 66.6% |
| far >80k | 41 | 41.1% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 2/20 (10.0%) | 16/65 |
| 3 | 3/20 (15.0%) | 23/65 |
| 5 | 3/20 (15.0%) | 23/65 |
| 10 | 5/20 (25.0%) | 31/65 |
| 20 | 5/20 (25.0%) | 40/65 |

@k=3 通过：Q112 Q116 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q111 Q113 Q114 Q115 Q117 Q118 Q119 Q120 Q121 Q122 Q123 Q124

### combined < 0.5 @k=3（42）

- `Q001` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q008` [multi-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q009` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q014` [single-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q018` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q027` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q030` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q034` [temporal/far] turn=0.00 kw=0.33 comb=0.17
- `Q038` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q040` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q048` [temporal/mid] turn=0.00 kw=0.50 comb=0.25
- `Q056` [multi-hop/far] turn=0.33 kw=0.50 comb=0.42
- `Q057` [multi-hop/far] turn=0.00 kw=0.25 comb=0.12
- `Q058` [multi-hop/far] turn=0.00 kw=0.33 comb=0.17
- `Q059` [multi-hop/far] turn=0.00 kw=0.86 comb=0.43
- `Q060` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q065` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q066` [multi-hop/far] turn=0.00 kw=0.86 comb=0.43
- `Q068` [multi-hop/mid] turn=0.00 kw=0.25 comb=0.12
- `Q069` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q074` [multi-hop/far] turn=0.00 kw=0.73 comb=0.36
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q079` [multi-hop/far] turn=0.00 kw=0.43 comb=0.21
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q084` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.12 kw=0.36 comb=0.24
- `Q088` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q089` [open-domain/far] turn=0.33 kw=0.38 comb=0.35
- `Q090` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q091` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q093` [open-domain/far] turn=0.00 kw=0.20 comb=0.10
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.00 kw=0.57 comb=0.29
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.33 kw=0.50 comb=0.42
- `Q100` [open-domain/far] turn=0.00 kw=0.35 comb=0.18
- `Q101` [open-domain/far] turn=0.00 kw=0.80 comb=0.40
