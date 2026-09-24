# Ember 检索评测（沈砚语料）

检索器：`CardSurfacing.matching_cards`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-lab` · 卡片 57 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**104/105 (99.1%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 50.0% | 33.9% | 53.1% | 29/105 | 51/105 |
| 3 | 66.2% | 49.9% | 67.1% | 41/105 | 76/105 |
| 5 | 74.4% | 58.4% | 74.2% | 51/105 | 87/105 |
| 10 | 84.4% | 73.2% | 81.3% | 66/105 | 100/105 |
| 20 | 93.2% | 88.2% | 82.3% | 84/105 | 103/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 57.5% | 28.4% | 86.5% |
| open-domain | 25 | 49.1% | 28.8% | 69.3% |
| single-hop | 29 | 80.0% | 66.7% | 93.4% |
| temporal | 25 | 76.5% | 74.0% | 14.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 69.0% |
| mid 30k–80k | 50 | 78.3% |
| far >80k | 41 | 50.5% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 4/20 (20.0%) | 30/65 |
| 3 | 6/20 (30.0%) | 41/65 |
| 5 | 7/20 (35.0%) | 45/65 |
| 10 | 10/20 (50.0%) | 49/65 |
| 20 | 12/20 (60.0%) | 55/65 |

@k=3 通过：Q111 Q112 Q115 Q116 Q123 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q114 Q117 Q118 Q119 Q120 Q121 Q122 Q124

### combined < 0.5 @k=3（29）

- `Q001` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q008` [multi-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q014` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q018` [single-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q031` [temporal/mid] turn=0.00 kw=1.00 comb=0.00
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q040` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q060` [multi-hop/far] turn=0.14 kw=0.50 comb=0.32
- `Q063` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q066` [multi-hop/far] turn=0.00 kw=0.86 comb=0.43
- `Q068` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q069` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q081` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.25 kw=0.33 comb=0.29
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.12 kw=0.79 comb=0.46
- `Q089` [open-domain/far] turn=0.33 kw=0.62 comb=0.48
- `Q092` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q093` [open-domain/far] turn=0.00 kw=0.60 comb=0.30
- `Q095` [open-domain/near] turn=0.00 kw=0.33 comb=0.17
- `Q098` [open-domain/far] turn=0.00 kw=0.50 comb=0.25 · L1 未覆盖
- `Q100` [open-domain/far] turn=0.00 kw=0.47 comb=0.24
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
