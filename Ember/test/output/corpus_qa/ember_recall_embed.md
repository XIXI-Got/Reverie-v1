# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`f:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-lab` · 卡片 57 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 50.4% | 27.0% | 73.9% | 24/105 | 57/105 |
| 3 | 64.1% | 42.3% | 86.0% | 35/105 | 80/105 |
| 5 | 73.8% | 56.9% | 90.7% | 48/105 | 88/105 |
| 10 | 81.0% | 67.0% | 95.0% | 58/105 | 101/105 |
| 20 | 89.5% | 79.3% | 99.7% | 75/105 | 105/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 56.7% | 29.0% | 84.5% |
| open-domain | 25 | 48.3% | 17.0% | 79.7% |
| single-hop | 29 | 83.0% | 69.5% | 96.5% |
| temporal | 25 | 65.8% | 50.0% | 81.5% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 69.6% |
| mid 30k–80k | 50 | 74.1% |
| far >80k | 41 | 50.1% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 5/20 (25.0%) | 30/65 |
| 3 | 8/20 (40.0%) | 39/65 |
| 5 | 10/20 (50.0%) | 46/65 |
| 10 | 12/20 (60.0%) | 53/65 |
| 20 | 15/20 (75.0%) | 60/65 |

@k=3 通过：Q108 Q110 Q111 Q112 Q113 Q115 Q117 Q123
@k=3 未过：Q106 Q107 Q109 Q114 Q116 Q118 Q119 Q120 Q121 Q122 Q124 Q125

### combined < 0.5 @k=3（25）

- `Q019` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q038` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q039` [temporal/far] turn=0.00 kw=0.50 comb=0.25
- `Q040` [temporal/near] turn=0.00 kw=0.33 comb=0.17
- `Q049` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q052` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q058` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q059` [multi-hop/far] turn=0.00 kw=0.43 comb=0.21
- `Q063` [multi-hop/far] turn=0.00 kw=0.67 comb=0.33
- `Q066` [multi-hop/far] turn=0.00 kw=0.86 comb=0.43
- `Q068` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q069` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q075` [multi-hop/far] turn=0.00 kw=0.25 comb=0.12
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q087` [open-domain/far] turn=0.00 kw=0.64 comb=0.32
- `Q089` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q093` [open-domain/far] turn=0.00 kw=0.80 comb=0.40
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.00 kw=0.71 comb=0.36
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q100` [open-domain/far] turn=0.00 kw=0.71 comb=0.35
- `Q101` [open-domain/far] turn=0.00 kw=0.80 comb=0.40
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
