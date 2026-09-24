# Ember 检索评测（沈砚语料）

检索器：`CardSurfacing.matching_cards`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-lab-qa` · 卡片 57 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**102/105 (97.1%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 43.1% | 23.9% | 50.3% | 20/105 | 47/105 |
| 3 | 62.3% | 42.1% | 65.8% | 36/105 | 74/105 |
| 5 | 69.1% | 50.2% | 70.9% | 43/105 | 85/105 |
| 10 | 79.0% | 62.9% | 74.7% | 53/105 | 95/105 |
| 20 | 90.9% | 82.0% | 78.8% | 74/105 | 105/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 52.1% | 18.3% | 85.8% |
| open-domain | 25 | 51.5% | 25.7% | 77.3% |
| single-hop | 29 | 75.9% | 60.3% | 91.4% |
| temporal | 25 | 68.0% | 62.0% | 4.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 67.9% |
| mid 30k–80k | 50 | 75.1% |
| far >80k | 41 | 44.8% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 3/20 (15.0%) | 20/65 |
| 3 | 5/20 (25.0%) | 34/65 |
| 5 | 7/20 (35.0%) | 41/65 |
| 10 | 9/20 (45.0%) | 46/65 |
| 20 | 14/20 (70.0%) | 57/65 |

@k=3 通过：Q111 Q112 Q114 Q116 Q123
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q115 Q117 Q118 Q119 Q120 Q121 Q122 Q124 Q125

### combined < 0.5 @k=3（31）

- `Q001` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q008` [multi-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q009` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q028` [single-hop/near] turn=0.00 kw=0.50 comb=0.25
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q038` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q046` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q052` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q055` [temporal/far] turn=0.00 kw=1.00 comb=0.00
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q059` [multi-hop/far] turn=0.00 kw=0.43 comb=0.21 · L1 未覆盖
- `Q060` [multi-hop/far] turn=0.00 kw=0.62 comb=0.31
- `Q063` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q066` [multi-hop/far] turn=0.00 kw=0.86 comb=0.43
- `Q069` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q070` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q084` [open-domain/far] turn=0.00 kw=0.67 comb=0.33
- `Q087` [open-domain/far] turn=0.00 kw=0.64 comb=0.32
- `Q089` [open-domain/far] turn=0.00 kw=0.75 comb=0.38
- `Q090` [open-domain/far] turn=0.00 kw=0.75 comb=0.38
- `Q091` [open-domain/far] turn=0.00 kw=0.86 comb=0.43
- `Q092` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q100` [open-domain/far] turn=0.00 kw=0.47 comb=0.24
- `Q101` [open-domain/far] turn=0.00 kw=0.80 comb=0.40
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
