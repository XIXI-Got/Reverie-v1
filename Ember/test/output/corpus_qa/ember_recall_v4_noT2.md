# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic-v2` · 卡片 363 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**104/105 (99.1%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 39.0% | 25.8% | 41.6% | 23/105 | 39/105 |
| 3 | 55.6% | 41.4% | 55.5% | 37/105 | 58/105 |
| 5 | 61.8% | 46.0% | 61.8% | 41/105 | 68/105 |
| 10 | 70.3% | 55.7% | 67.7% | 48/105 | 81/105 |
| 20 | 76.9% | 62.2% | 78.3% | 51/105 | 88/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 42.1% | 17.7% | 66.5% |
| open-domain | 25 | 39.6% | 19.3% | 59.9% |
| single-hop | 29 | 77.6% | 69.0% | 86.2% |
| temporal | 25 | 60.0% | 56.0% | 4.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 76.2% |
| mid 30k–80k | 50 | 64.6% |
| far >80k | 41 | 37.5% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 0/20 (0.0%) | 6/65 |
| 3 | 1/20 (5.0%) | 16/65 |
| 5 | 1/20 (5.0%) | 20/65 |
| 10 | 4/20 (20.0%) | 32/65 |
| 20 | 5/20 (25.0%) | 37/65 |

@k=3 通过：Q112
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q111 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q123 Q124 Q125

### combined < 0.5 @k=3（47）

- `Q001` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q005` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q008` [multi-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q009` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q027` [single-hop/near] turn=0.00 kw=0.67 comb=0.33
- `Q029` [single-hop/near] turn=0.00 kw=0.50 comb=0.25
- `Q033` [temporal/mid] turn=0.00 kw=0.00 comb=0.25
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q038` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q043` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q046` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q047` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q049` [temporal/mid] turn=0.00 kw=1.00 comb=0.00
- `Q054` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q057` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q058` [multi-hop/far] turn=0.00 kw=0.33 comb=0.17
- `Q059` [multi-hop/far] turn=0.20 kw=0.71 comb=0.46
- `Q060` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q061` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q064` [multi-hop/mid] turn=0.00 kw=0.62 comb=0.31
- `Q065` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q067` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q068` [multi-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q069` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q070` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q074` [multi-hop/far] turn=0.17 kw=0.82 comb=0.49
- `Q075` [multi-hop/far] turn=0.00 kw=0.25 comb=0.12
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q079` [multi-hop/far] turn=0.00 kw=0.71 comb=0.36
- `Q083` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q084` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.43 comb=0.21
- `Q089` [open-domain/far] turn=0.33 kw=0.50 comb=0.42
- `Q090` [open-domain/far] turn=0.00 kw=0.25 comb=0.12
- `Q091` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q093` [open-domain/far] turn=0.00 kw=0.20 comb=0.10
- `Q094` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.00 kw=0.71 comb=0.36
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.33 kw=0.50 comb=0.42
- `Q100` [open-domain/far] turn=0.00 kw=0.29 comb=0.15
- `Q105` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
