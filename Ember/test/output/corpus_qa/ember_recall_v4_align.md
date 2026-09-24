# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic-v2` · 卡片 363 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**104/105 (99.1%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 44.7% | 28.6% | 41.7% | 24/105 | 51/105 |
| 3 | 64.4% | 50.6% | 57.3% | 44/105 | 69/105 |
| 5 | 70.4% | 56.7% | 63.1% | 49/105 | 76/105 |
| 10 | 75.7% | 61.4% | 70.5% | 53/105 | 89/105 |
| 20 | 83.3% | 73.3% | 74.3% | 66/105 | 94/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 47.3% | 21.8% | 72.9% |
| open-domain | 25 | 35.4% | 16.0% | 54.7% |
| single-hop | 29 | 84.5% | 77.6% | 91.4% |
| temporal | 25 | 88.0% | 84.0% | 4.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 83.3% |
| mid 30k–80k | 50 | 80.7% |
| far >80k | 41 | 38.1% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 4/20 (20.0%) | 17/65 |
| 3 | 4/20 (20.0%) | 25/65 |
| 5 | 4/20 (20.0%) | 27/65 |
| 10 | 5/20 (25.0%) | 32/65 |
| 20 | 6/20 (30.0%) | 38/65 |

@k=3 通过：Q111 Q112 Q123 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q124

### combined < 0.5 @k=3（36）

- `Q001` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q004` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q008` [multi-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q009` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q056` [multi-hop/far] turn=0.33 kw=0.50 comb=0.42
- `Q057` [multi-hop/far] turn=0.00 kw=0.25 comb=0.12
- `Q058` [multi-hop/far] turn=0.00 kw=0.33 comb=0.17
- `Q059` [multi-hop/far] turn=0.00 kw=0.43 comb=0.21
- `Q060` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q068` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q069` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q070` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q071` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q074` [multi-hop/far] turn=0.00 kw=0.36 comb=0.18
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q079` [multi-hop/far] turn=0.00 kw=0.57 comb=0.29
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q084` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q088` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q089` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q090` [open-domain/far] turn=0.00 kw=0.25 comb=0.12
- `Q091` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q092` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q093` [open-domain/far] turn=0.00 kw=0.20 comb=0.10
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.00 kw=0.43 comb=0.21
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q100` [open-domain/far] turn=0.00 kw=0.29 comb=0.15
- `Q105` [open-domain/far] turn=0.50 kw=0.33 comb=0.42
