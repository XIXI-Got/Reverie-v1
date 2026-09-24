# Ember 检索评测（沈砚语料）

检索器：`CardSurfacing.matching_cards`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-lab-qa` · 卡片 57 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 43.7% | 27.7% | 51.0% | 24/105 | 47/105 |
| 3 | 58.4% | 40.5% | 63.9% | 33/105 | 68/105 |
| 5 | 65.2% | 47.2% | 68.9% | 39/105 | 78/105 |
| 10 | 75.5% | 61.4% | 73.3% | 51/105 | 91/105 |
| 20 | 88.9% | 81.1% | 78.7% | 75/105 | 103/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 52.5% | 19.9% | 85.0% |
| open-domain | 25 | 52.7% | 29.3% | 76.1% |
| single-hop | 29 | 70.7% | 53.4% | 87.9% |
| temporal | 25 | 56.0% | 58.0% | 2.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 67.9% |
| mid 30k–80k | 50 | 63.6% |
| far >80k | 41 | 48.8% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 3/20 (15.0%) | 23/65 |
| 3 | 4/20 (20.0%) | 37/65 |
| 5 | 6/20 (30.0%) | 39/65 |
| 10 | 9/20 (45.0%) | 50/65 |
| 20 | 13/20 (65.0%) | 55/65 |

@k=3 通过：Q111 Q112 Q114 Q116
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q115 Q117 Q118 Q119 Q120 Q121 Q122 Q123 Q124 Q125

### combined < 0.5 @k=3（37）

- `Q001` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q008` [multi-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q009` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q028` [single-hop/near] turn=0.00 kw=0.50 comb=0.25
- `Q033` [temporal/mid] turn=0.50 kw=0.00 comb=0.25
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q035` [temporal/mid] turn=0.50 kw=0.00 comb=0.25
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q038` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q045` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q046` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q047` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q049` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q050` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q052` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q059` [multi-hop/far] turn=0.00 kw=0.43 comb=0.21
- `Q060` [multi-hop/far] turn=0.00 kw=0.62 comb=0.31
- `Q063` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q068` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q069` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q070` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.25 kw=0.67 comb=0.46
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.71 comb=0.36
- `Q089` [open-domain/far] turn=0.00 kw=0.38 comb=0.19
- `Q090` [open-domain/far] turn=0.00 kw=0.75 comb=0.38
- `Q091` [open-domain/far] turn=0.00 kw=0.86 comb=0.43
- `Q092` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q100` [open-domain/far] turn=0.00 kw=0.47 comb=0.24
- `Q101` [open-domain/far] turn=0.00 kw=0.80 comb=0.40
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
