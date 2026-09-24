# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic-v2` · 卡片 470 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**104/105 (99.1%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 45.4% | 30.6% | 42.2% | 23/105 | 51/105 |
| 3 | 59.9% | 45.4% | 53.8% | 36/105 | 70/105 |
| 5 | 67.4% | 54.9% | 58.4% | 45/105 | 77/105 |
| 10 | 74.2% | 62.4% | 64.0% | 53/105 | 84/105 |
| 20 | 82.3% | 71.7% | 71.0% | 63/105 | 94/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 46.7% | 24.2% | 69.2% |
| open-domain | 25 | 41.1% | 28.0% | 54.3% |
| single-hop | 29 | 73.9% | 61.5% | 86.2% |
| temporal | 25 | 76.0% | 66.0% | 0.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 78.6% |
| mid 30k–80k | 50 | 69.3% |
| far >80k | 41 | 41.9% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 2/20 (10.0%) | 19/65 |
| 3 | 4/20 (20.0%) | 30/65 |
| 5 | 4/20 (20.0%) | 35/65 |
| 10 | 5/20 (25.0%) | 40/65 |
| 20 | 6/20 (30.0%) | 45/65 |

@k=3 通过：Q111 Q112 Q123 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q124

### combined < 0.5 @k=3（35）

- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q005` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q008` [multi-hop/mid] turn=0.33 kw=0.33 comb=0.33
- `Q013` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q014` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q018` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q031` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q039` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q056` [multi-hop/far] turn=0.00 kw=0.33 comb=0.17
- `Q057` [multi-hop/far] turn=0.25 kw=0.50 comb=0.38
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q059` [multi-hop/far] turn=0.00 kw=0.43 comb=0.21
- `Q060` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q066` [multi-hop/far] turn=0.00 kw=0.71 comb=0.36
- `Q068` [multi-hop/mid] turn=0.00 kw=0.25 comb=0.12
- `Q069` [multi-hop/far] turn=0.00 kw=0.20 comb=0.10
- `Q074` [multi-hop/far] turn=0.00 kw=0.55 comb=0.27
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q077` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q079` [multi-hop/far] turn=0.00 kw=0.86 comb=0.43
- `Q081` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.21 comb=0.11
- `Q089` [open-domain/far] turn=0.00 kw=0.25 comb=0.12
- `Q091` [open-domain/far] turn=0.00 kw=0.43 comb=0.21
- `Q092` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q093` [open-domain/far] turn=0.00 kw=0.40 comb=0.20
- `Q095` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q096` [open-domain/mid] turn=0.33 kw=0.57 comb=0.45
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.33 kw=0.50 comb=0.42
- `Q100` [open-domain/far] turn=0.00 kw=0.35 comb=0.18
