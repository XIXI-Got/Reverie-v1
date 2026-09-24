# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic-v2` · 卡片 470 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 43.9% | 27.4% | 42.4% | 20/105 | 50/105 |
| 3 | 59.9% | 43.1% | 56.2% | 34/105 | 69/105 |
| 5 | 70.4% | 55.7% | 63.2% | 46/105 | 77/105 |
| 10 | 78.4% | 66.3% | 67.6% | 58/105 | 88/105 |
| 20 | 85.3% | 75.9% | 70.9% | 71/105 | 96/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 43.9% | 20.7% | 67.1% |
| open-domain | 25 | 44.8% | 26.0% | 63.6% |
| single-hop | 29 | 71.5% | 54.6% | 88.5% |
| temporal | 25 | 78.0% | 70.0% | 0.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 77.4% |
| mid 30k–80k | 50 | 70.9% |
| far >80k | 41 | 40.5% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 2/20 (10.0%) | 20/65 |
| 3 | 4/20 (20.0%) | 30/65 |
| 5 | 4/20 (20.0%) | 35/65 |
| 10 | 5/20 (25.0%) | 40/65 |
| 20 | 7/20 (35.0%) | 46/65 |

@k=3 通过：Q111 Q112 Q123 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q124

### combined < 0.5 @k=3（36）

- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q005` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q008` [multi-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q013` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q014` [single-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q029` [single-hop/near] turn=0.00 kw=0.50 comb=0.25
- `Q031` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q039` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q056` [multi-hop/far] turn=0.00 kw=0.33 comb=0.17
- `Q057` [multi-hop/far] turn=0.25 kw=0.50 comb=0.38
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q059` [multi-hop/far] turn=0.00 kw=0.57 comb=0.29
- `Q060` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q066` [multi-hop/far] turn=0.00 kw=0.57 comb=0.29
- `Q068` [multi-hop/mid] turn=0.00 kw=0.25 comb=0.12
- `Q069` [multi-hop/far] turn=0.00 kw=0.20 comb=0.10
- `Q070` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q074` [multi-hop/far] turn=0.00 kw=0.55 comb=0.27
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q077` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q079` [multi-hop/far] turn=0.00 kw=0.86 comb=0.43
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q084` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.21 comb=0.11
- `Q089` [open-domain/far] turn=0.00 kw=0.25 comb=0.12
- `Q091` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q093` [open-domain/far] turn=0.00 kw=0.60 comb=0.30
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.33 kw=0.57 comb=0.45
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.33 kw=0.50 comb=0.42
- `Q100` [open-domain/far] turn=0.00 kw=0.35 comb=0.18
