# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-lab-qa` · 卡片 57 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 3 | 71.1% | 53.6% | 70.2% | 46/105 | 81/105 |
| 20 | 94.2% | 88.8% | 79.1% | 85/105 | 105/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 60.4% | 30.1% | 90.6% |
| open-domain | 25 | 54.0% | 29.7% | 78.4% |
| single-hop | 29 | 88.8% | 81.0% | 96.5% |
| temporal | 25 | 79.0% | 70.0% | 10.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 79.2% |
| mid 30k–80k | 50 | 81.3% |
| far >80k | 41 | 56.0% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 3 | 7/20 (35.0%) | 40/65 |
| 20 | 13/20 (65.0%) | 58/65 |

@k=3 通过：Q111 Q112 Q114 Q115 Q116 Q123 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q117 Q118 Q119 Q120 Q121 Q122 Q124

### combined < 0.5 @k=3（24）

- `Q008` [multi-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q028` [single-hop/near] turn=0.00 kw=0.00 comb=0.00
- `Q035` [temporal/mid] turn=0.00 kw=0.00 comb=0.25
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q048` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q049` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q059` [multi-hop/far] turn=0.20 kw=0.71 comb=0.46
- `Q068` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.67 comb=0.33
- `Q087` [open-domain/far] turn=0.00 kw=0.71 comb=0.36
- `Q089` [open-domain/far] turn=0.00 kw=0.62 comb=0.31
- `Q090` [open-domain/far] turn=0.00 kw=0.75 comb=0.38
- `Q091` [open-domain/far] turn=0.00 kw=0.86 comb=0.43
- `Q092` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.00 kw=0.71 comb=0.36
- `Q099` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q100` [open-domain/far] turn=0.00 kw=0.47 comb=0.24
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
