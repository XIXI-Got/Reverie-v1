# Ember 检索评测（沈砚语料）

检索器：`CardSurfacing.matching_cards`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-lab` · 卡片 57 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 40.9% | 25.6% | 48.6% | 22/105 | 40/105 |
| 3 | 59.0% | 41.4% | 64.8% | 33/105 | 66/105 |
| 5 | 68.7% | 50.9% | 71.8% | 42/105 | 83/105 |
| 10 | 77.9% | 62.5% | 77.5% | 52/105 | 92/105 |
| 20 | 91.7% | 85.3% | 83.8% | 79/105 | 103/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 55.7% | 26.7% | 84.8% |
| open-domain | 25 | 47.6% | 26.2% | 69.1% |
| single-hop | 29 | 70.1% | 51.7% | 88.5% |
| temporal | 25 | 61.0% | 60.0% | 12.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 72.0% |
| mid 30k–80k | 50 | 68.8% |
| far >80k | 41 | 42.6% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 4/20 (20.0%) | 21/65 |
| 3 | 6/20 (30.0%) | 33/65 |
| 5 | 8/20 (40.0%) | 41/65 |
| 10 | 9/20 (45.0%) | 47/65 |
| 20 | 12/20 (60.0%) | 57/65 |

@k=3 通过：Q109 Q111 Q112 Q114 Q116 Q123
@k=3 未过：Q106 Q107 Q108 Q110 Q113 Q115 Q117 Q118 Q119 Q120 Q121 Q122 Q124 Q125

### combined < 0.5 @k=3（39）

- `Q002` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q007` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q008` [multi-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q009` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q018` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q019` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q030` [single-hop/near] turn=0.00 kw=0.67 comb=0.33
- `Q033` [temporal/mid] turn=0.50 kw=0.00 comb=0.25
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q038` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q040` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q046` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q051` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q052` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q055` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q057` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q059` [multi-hop/far] turn=0.20 kw=0.43 comb=0.31
- `Q060` [multi-hop/far] turn=0.00 kw=0.62 comb=0.31
- `Q063` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q066` [multi-hop/far] turn=0.00 kw=0.86 comb=0.43
- `Q070` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q084` [open-domain/far] turn=0.00 kw=0.67 comb=0.33
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.12 kw=0.86 comb=0.49
- `Q089` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q090` [open-domain/far] turn=0.00 kw=0.75 comb=0.38
- `Q092` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q093` [open-domain/far] turn=0.00 kw=0.80 comb=0.40
- `Q096` [open-domain/mid] turn=0.33 kw=0.43 comb=0.38
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q100` [open-domain/far] turn=0.00 kw=0.47 comb=0.24
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
