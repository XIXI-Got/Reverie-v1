# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic` · 卡片 939 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**104/105 (99.1%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 41.3% | 28.1% | 39.8% | 24/105 | 41/105 |
| 3 | 54.1% | 40.2% | 51.3% | 34/105 | 58/105 |
| 5 | 62.5% | 47.4% | 58.7% | 38/105 | 71/105 |
| 10 | 71.3% | 57.3% | 66.0% | 50/105 | 80/105 |
| 20 | 79.6% | 69.0% | 70.7% | 62/105 | 87/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 44.5% | 21.6% | 67.5% |
| open-domain | 25 | 32.9% | 15.0% | 50.8% |
| single-hop | 29 | 68.1% | 58.1% | 78.2% |
| temporal | 25 | 69.0% | 64.0% | 4.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 48.8% |
| mid 30k–80k | 50 | 72.5% |
| far >80k | 41 | 33.5% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 2/20 (10.0%) | 12/65 |
| 3 | 2/20 (10.0%) | 16/65 |
| 5 | 2/20 (10.0%) | 20/65 |
| 10 | 3/20 (15.0%) | 26/65 |
| 20 | 4/20 (20.0%) | 33/65 |

@k=3 通过：Q111 Q123
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q112 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q124 Q125

### combined < 0.5 @k=3（47）

- `Q001` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q005` [single-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q008` [multi-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q010` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q014` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q027` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q028` [single-hop/near] turn=0.00 kw=0.00 comb=0.00
- `Q029` [single-hop/near] turn=0.00 kw=0.50 comb=0.25
- `Q030` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q031` [temporal/mid] turn=0.00 kw=1.00 comb=0.00
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q035` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q039` [temporal/far] turn=0.00 kw=0.00 comb=0.12
- `Q052` [temporal/near] turn=0.00 kw=0.00 comb=0.25
- `Q055` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q056` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q057` [multi-hop/far] turn=0.25 kw=0.50 comb=0.38
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q060` [multi-hop/far] turn=0.00 kw=0.25 comb=0.12
- `Q063` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q066` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q068` [multi-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q069` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q070` [multi-hop/far] turn=0.00 kw=0.40 comb=0.20
- `Q071` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q077` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q078` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q079` [multi-hop/far] turn=0.00 kw=0.29 comb=0.14
- `Q081` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q084` [open-domain/far] turn=0.00 kw=0.67 comb=0.33
- `Q086` [open-domain/mid] turn=0.00 kw=0.00 comb=0.00
- `Q087` [open-domain/far] turn=0.00 kw=0.36 comb=0.18
- `Q088` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q089` [open-domain/far] turn=0.33 kw=0.38 comb=0.35
- `Q090` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q091` [open-domain/far] turn=0.00 kw=0.43 comb=0.21
- `Q093` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q095` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q098` [open-domain/far] turn=0.00 kw=0.50 comb=0.25 · L1 未覆盖
- `Q099` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q100` [open-domain/far] turn=0.00 kw=0.24 comb=0.12
- `Q101` [open-domain/far] turn=0.00 kw=0.60 comb=0.30
- `Q105` [open-domain/far] turn=0.50 kw=0.33 comb=0.42
