# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-lab-qa` · 卡片 57 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 3 | 72.0% | 54.7% | 68.8% | 46/105 | 83/105 |
| 20 | 93.8% | 88.2% | 78.8% | 84/105 | 105/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 56.5% | 25.6% | 87.3% |
| open-domain | 25 | 59.7% | 36.3% | 83.0% |
| single-hop | 29 | 87.9% | 79.9% | 96.0% |
| temporal | 25 | 82.0% | 74.0% | 4.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 78.0% |
| mid 30k–80k | 50 | 85.1% |
| far >80k | 41 | 54.0% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 3 | 7/20 (35.0%) | 38/65 |
| 20 | 15/20 (75.0%) | 60/65 |

@k=3 通过：Q111 Q112 Q114 Q115 Q116 Q123 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q117 Q118 Q119 Q120 Q121 Q122 Q124

### combined < 0.5 @k=3（22）

- `Q008` [multi-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q018` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q027` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q054` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q059` [multi-hop/far] turn=0.00 kw=0.43 comb=0.21
- `Q068` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q070` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.64 comb=0.32
- `Q089` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q090` [open-domain/far] turn=0.00 kw=0.75 comb=0.38
- `Q091` [open-domain/far] turn=0.00 kw=0.86 comb=0.43
- `Q100` [open-domain/far] turn=0.00 kw=0.53 comb=0.26
- `Q101` [open-domain/far] turn=0.00 kw=0.80 comb=0.40
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
