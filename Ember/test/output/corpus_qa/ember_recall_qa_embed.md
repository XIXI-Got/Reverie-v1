# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-lab-qa` · 卡片 57 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 42.2% | 24.9% | 53.9% | 21/105 | 47/105 |
| 3 | 56.2% | 38.6% | 66.2% | 31/105 | 62/105 |
| 5 | 62.7% | 44.9% | 71.9% | 35/105 | 75/105 |
| 10 | 70.2% | 55.2% | 75.2% | 46/105 | 86/105 |
| 20 | 84.2% | 74.2% | 78.4% | 65/105 | 99/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 53.3% | 24.2% | 82.4% |
| open-domain | 25 | 51.5% | 26.2% | 76.8% |
| single-hop | 29 | 75.0% | 59.2% | 90.8% |
| temporal | 25 | 42.0% | 42.0% | 10.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 44.6% |
| mid 30k–80k | 50 | 65.2% |
| far >80k | 41 | 49.1% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 1/20 (5.0%) | 23/65 |
| 3 | 5/20 (25.0%) | 36/65 |
| 5 | 7/20 (35.0%) | 43/65 |
| 10 | 9/20 (45.0%) | 47/65 |
| 20 | 12/20 (60.0%) | 55/65 |

@k=3 通过：Q108 Q111 Q112 Q116 Q123
@k=3 未过：Q106 Q107 Q109 Q110 Q113 Q114 Q115 Q117 Q118 Q119 Q120 Q121 Q122 Q124 Q125

### combined < 0.5 @k=3（43）

- `Q004` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q008` [multi-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q018` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q027` [single-hop/near] turn=0.00 kw=0.67 comb=0.33
- `Q028` [single-hop/near] turn=0.00 kw=0.00 comb=0.00
- `Q030` [single-hop/near] turn=0.00 kw=0.67 comb=0.33
- `Q033` [temporal/mid] turn=0.50 kw=0.00 comb=0.25
- `Q035` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q036` [temporal/far] turn=0.50 kw=0.00 comb=0.25
- `Q038` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q039` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q040` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q043` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q046` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q048` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q049` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q050` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q051` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q052` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q053` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q057` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q059` [multi-hop/far] turn=0.00 kw=0.43 comb=0.21
- `Q063` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q068` [multi-hop/mid] turn=0.00 kw=0.25 comb=0.12
- `Q069` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q070` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q081` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.67 comb=0.33
- `Q087` [open-domain/far] turn=0.12 kw=0.79 comb=0.46
- `Q089` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q090` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q091` [open-domain/far] turn=0.00 kw=0.86 comb=0.43
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.00 kw=0.71 comb=0.36
- `Q099` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q100` [open-domain/far] turn=0.00 kw=0.53 comb=0.26
- `Q101` [open-domain/far] turn=0.00 kw=0.80 comb=0.40
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
