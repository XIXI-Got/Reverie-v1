# Ember 检索评测（沈砚语料）

检索器：`CardSurfacing.matching_cards`
记忆库：`f:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic` · 卡片 939 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 28.1% | 17.4% | 38.8% | 15/105 | 30/105 |
| 3 | 45.6% | 31.8% | 59.4% | 27/105 | 48/105 |
| 5 | 55.3% | 36.9% | 73.6% | 31/105 | 60/105 |
| 10 | 64.3% | 46.5% | 82.0% | 40/105 | 69/105 |
| 20 | 74.7% | 58.3% | 91.0% | 51/105 | 86/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 35.6% | 21.1% | 50.1% |
| open-domain | 25 | 37.0% | 19.7% | 54.3% |
| single-hop | 29 | 65.5% | 55.2% | 75.9% |
| temporal | 25 | 41.5% | 28.0% | 55.1% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 48.8% |
| mid 30k–80k | 50 | 56.7% |
| far >80k | 41 | 31.0% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 1/20 (5.0%) | 10/65 |
| 3 | 1/20 (5.0%) | 16/65 |
| 5 | 2/20 (10.0%) | 20/65 |
| 10 | 2/20 (10.0%) | 27/65 |
| 20 | 2/20 (10.0%) | 31/65 |

@k=3 通过：Q112
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q111 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q123 Q124 Q125

### combined < 0.5 @k=3（57）

- `Q001` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q005` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q006` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q007` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q008` [multi-hop/mid] turn=0.33 kw=0.33 comb=0.33
- `Q009` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q010` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q014` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q027` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q029` [single-hop/near] turn=0.00 kw=0.50 comb=0.25
- `Q032` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q034` [temporal/far] turn=0.00 kw=0.33 comb=0.17
- `Q035` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q038` [temporal/mid] turn=0.00 kw=0.50 comb=0.25
- `Q040` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q043` [temporal/mid] turn=0.00 kw=0.33 comb=0.17
- `Q044` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q045` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q048` [temporal/mid] turn=0.00 kw=0.50 comb=0.25
- `Q050` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q052` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q055` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q056` [multi-hop/far] turn=0.00 kw=0.17 comb=0.08
- `Q057` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q058` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q059` [multi-hop/far] turn=0.00 kw=0.43 comb=0.21
- `Q060` [multi-hop/far] turn=0.00 kw=0.38 comb=0.19
- `Q065` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q066` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q067` [multi-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q068` [multi-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q069` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q070` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q071` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q074` [multi-hop/far] turn=0.00 kw=0.45 comb=0.23
- `Q075` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q077` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q078` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q079` [multi-hop/far] turn=0.00 kw=0.14 comb=0.07
- `Q083` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q084` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q085` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.14 comb=0.07
- `Q088` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q089` [open-domain/far] turn=0.00 kw=0.38 comb=0.19
- `Q090` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q091` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q093` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
