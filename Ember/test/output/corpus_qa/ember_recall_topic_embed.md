# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`f:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic` · 卡片 939 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 39.0% | 21.2% | 56.7% | 16/105 | 46/105 |
| 3 | 52.6% | 33.7% | 71.4% | 28/105 | 59/105 |
| 5 | 56.6% | 38.9% | 74.2% | 31/105 | 64/105 |
| 10 | 62.6% | 44.8% | 80.4% | 35/105 | 72/105 |
| 20 | 71.5% | 55.5% | 87.5% | 45/105 | 83/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 50.5% | 26.3% | 74.8% |
| open-domain | 25 | 30.8% | 12.3% | 49.2% |
| single-hop | 29 | 67.8% | 55.2% | 80.5% |
| temporal | 25 | 58.9% | 38.0% | 79.7% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 45.2% |
| mid 30k–80k | 50 | 67.5% |
| far >80k | 41 | 37.0% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 2/20 (10.0%) | 10/65 |
| 3 | 3/20 (15.0%) | 25/65 |
| 5 | 3/20 (15.0%) | 31/65 |
| 10 | 4/20 (20.0%) | 33/65 |
| 20 | 5/20 (25.0%) | 37/65 |

@k=3 通过：Q111 Q112 Q116
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q114 Q115 Q117 Q118 Q119 Q120 Q121 Q122 Q123 Q124 Q125

### combined < 0.5 @k=3（46）

- `Q001` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q005` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q008` [multi-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q010` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q018` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q027` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q029` [single-hop/near] turn=0.00 kw=0.00 comb=0.00
- `Q030` [single-hop/near] turn=0.00 kw=0.67 comb=0.33
- `Q034` [temporal/far] turn=0.00 kw=0.83 comb=0.42
- `Q038` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q039` [temporal/far] turn=0.00 kw=0.50 comb=0.25
- `Q040` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q042` [temporal/mid] turn=0.00 kw=0.50 comb=0.25
- `Q049` [temporal/mid] turn=0.00 kw=0.50 comb=0.25
- `Q053` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q057` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q058` [multi-hop/far] turn=0.00 kw=0.33 comb=0.17
- `Q059` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q060` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q065` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q066` [multi-hop/far] turn=0.00 kw=0.71 comb=0.36
- `Q069` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q070` [multi-hop/far] turn=0.00 kw=0.40 comb=0.20
- `Q071` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q074` [multi-hop/far] turn=0.00 kw=0.91 comb=0.45
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q078` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q079` [multi-hop/far] turn=0.00 kw=0.57 comb=0.29
- `Q081` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q084` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q086` [open-domain/mid] turn=0.00 kw=0.00 comb=0.00
- `Q087` [open-domain/far] turn=0.00 kw=0.21 comb=0.11
- `Q089` [open-domain/far] turn=0.00 kw=0.25 comb=0.12
- `Q090` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q091` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q093` [open-domain/far] turn=0.00 kw=0.20 comb=0.10
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.00 kw=0.71 comb=0.36
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q100` [open-domain/far] turn=0.00 kw=0.24 comb=0.12
- `Q101` [open-domain/far] turn=0.00 kw=0.60 comb=0.30
- `Q105` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
