# Ember 检索评测（沈砚语料）

检索器：`CardSurfacing.matching_cards`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-lab` · 卡片 57 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 43.0% | 29.1% | 49.4% | 25/105 | 46/105 |
| 3 | 60.9% | 44.2% | 64.7% | 36/105 | 71/105 |
| 5 | 67.6% | 50.3% | 70.1% | 41/105 | 79/105 |
| 10 | 80.2% | 67.0% | 79.7% | 56/105 | 94/105 |
| 20 | 90.4% | 84.0% | 83.0% | 79/105 | 101/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 54.4% | 24.1% | 84.6% |
| open-domain | 25 | 51.9% | 30.7% | 73.2% |
| single-hop | 29 | 69.2% | 53.4% | 85.1% |
| temporal | 25 | 67.0% | 68.0% | 12.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 72.0% |
| mid 30k–80k | 50 | 67.3% |
| far >80k | 41 | 49.3% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 4/20 (20.0%) | 27/65 |
| 3 | 7/20 (35.0%) | 41/65 |
| 5 | 9/20 (45.0%) | 47/65 |
| 10 | 10/20 (50.0%) | 51/65 |
| 20 | 14/20 (70.0%) | 56/65 |

@k=3 通过：Q109 Q110 Q111 Q112 Q114 Q116 Q125
@k=3 未过：Q106 Q107 Q108 Q113 Q115 Q117 Q118 Q119 Q120 Q121 Q122 Q123 Q124

### combined < 0.5 @k=3（34）

- `Q001` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q007` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q008` [multi-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q009` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q018` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q030` [single-hop/near] turn=0.00 kw=0.67 comb=0.33
- `Q033` [temporal/mid] turn=0.50 kw=0.00 comb=0.25
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q038` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q043` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q045` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q046` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q052` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q057` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q059` [multi-hop/far] turn=0.20 kw=0.43 comb=0.31
- `Q060` [multi-hop/far] turn=0.00 kw=0.62 comb=0.31
- `Q063` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q068` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q069` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q070` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.25 kw=0.33 comb=0.29
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.71 comb=0.36
- `Q089` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q090` [open-domain/far] turn=0.00 kw=0.75 comb=0.38
- `Q092` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q100` [open-domain/far] turn=0.00 kw=0.47 comb=0.24
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
