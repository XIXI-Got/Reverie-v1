# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic-v2` · 卡片 470 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 43.2% | 25.7% | 45.1% | 22/105 | 44/105 |
| 3 | 57.9% | 39.5% | 57.2% | 33/105 | 63/105 |
| 5 | 66.1% | 48.7% | 62.0% | 42/105 | 72/105 |
| 10 | 79.8% | 67.7% | 68.1% | 59/105 | 90/105 |
| 20 | 83.6% | 73.0% | 70.4% | 66/105 | 95/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 46.1% | 21.3% | 70.8% |
| open-domain | 25 | 42.9% | 22.2% | 63.7% |
| single-hop | 29 | 70.0% | 51.1% | 88.8% |
| temporal | 25 | 71.0% | 62.0% | 0.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 73.8% |
| mid 30k–80k | 50 | 69.7% |
| far >80k | 41 | 38.0% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 3/20 (15.0%) | 23/65 |
| 3 | 3/20 (15.0%) | 29/65 |
| 5 | 4/20 (20.0%) | 35/65 |
| 10 | 7/20 (35.0%) | 46/65 |
| 20 | 10/20 (50.0%) | 52/65 |

@k=3 通过：Q111 Q112 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q123 Q124

### combined < 0.5 @k=3（42）

- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q004` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q005` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q008` [multi-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q014` [single-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q018` [single-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q029` [single-hop/near] turn=0.00 kw=0.50 comb=0.25
- `Q031` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q046` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q054` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q057` [multi-hop/far] turn=0.25 kw=0.50 comb=0.38
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q059` [multi-hop/far] turn=0.20 kw=0.71 comb=0.46
- `Q060` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q062` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q065` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q066` [multi-hop/far] turn=0.00 kw=0.57 comb=0.29
- `Q068` [multi-hop/mid] turn=0.00 kw=0.25 comb=0.12
- `Q069` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q070` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q074` [multi-hop/far] turn=0.00 kw=0.64 comb=0.32
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q077` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q079` [multi-hop/far] turn=0.00 kw=0.86 comb=0.43
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q084` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.12 kw=0.29 comb=0.21
- `Q089` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q091` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q093` [open-domain/far] turn=0.00 kw=0.40 comb=0.20
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.33 kw=0.57 comb=0.45
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q100` [open-domain/far] turn=0.00 kw=0.41 comb=0.21
- `Q101` [open-domain/far] turn=0.00 kw=0.80 comb=0.40
- `Q102` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q105` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
