# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic-v2` · 卡片 495 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**104/105 (99.1%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 39.7% | 24.4% | 41.7% | 18/105 | 43/105 |
| 3 | 56.6% | 40.4% | 53.6% | 33/105 | 63/105 |
| 5 | 64.4% | 48.2% | 58.7% | 41/105 | 72/105 |
| 10 | 73.3% | 58.0% | 65.7% | 48/105 | 85/105 |
| 20 | 79.0% | 65.8% | 70.3% | 57/105 | 90/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 47.1% | 22.9% | 71.4% |
| open-domain | 25 | 36.9% | 20.7% | 53.0% |
| single-hop | 29 | 68.7% | 52.9% | 84.5% |
| temporal | 25 | 72.0% | 64.0% | 0.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 71.4% |
| mid 30k–80k | 50 | 67.2% |
| far >80k | 41 | 38.5% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 2/20 (10.0%) | 19/65 |
| 3 | 3/20 (15.0%) | 27/65 |
| 5 | 4/20 (20.0%) | 35/65 |
| 10 | 5/20 (25.0%) | 41/65 |
| 20 | 6/20 (30.0%) | 44/65 |

@k=3 通过：Q111 Q112 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q123 Q124

### combined < 0.5 @k=3（42）

- `Q001` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q005` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q008` [multi-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q010` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q013` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q014` [single-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q018` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q031` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q047` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q056` [multi-hop/far] turn=0.00 kw=0.17 comb=0.08
- `Q057` [multi-hop/far] turn=0.25 kw=0.50 comb=0.38
- `Q058` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q059` [multi-hop/far] turn=0.20 kw=0.71 comb=0.46
- `Q060` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q066` [multi-hop/far] turn=0.00 kw=0.71 comb=0.36
- `Q068` [multi-hop/mid] turn=0.00 kw=0.25 comb=0.12
- `Q069` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q070` [multi-hop/far] turn=0.00 kw=0.40 comb=0.20
- `Q071` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q074` [multi-hop/far] turn=0.00 kw=0.36 comb=0.18
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q081` [open-domain/near] turn=0.00 kw=0.00 comb=0.00
- `Q083` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q084` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
- `Q085` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q086` [open-domain/mid] turn=0.00 kw=0.33 comb=0.17
- `Q087` [open-domain/far] turn=0.00 kw=0.29 comb=0.14
- `Q088` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q089` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q090` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q091` [open-domain/far] turn=0.00 kw=0.14 comb=0.07
- `Q093` [open-domain/far] turn=0.00 kw=0.40 comb=0.20
- `Q095` [open-domain/near] turn=0.00 kw=0.33 comb=0.17
- `Q096` [open-domain/mid] turn=0.00 kw=0.57 comb=0.29
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.33 kw=0.50 comb=0.42
- `Q100` [open-domain/far] turn=0.00 kw=0.41 comb=0.21
- `Q101` [open-domain/far] turn=0.00 kw=0.60 comb=0.30
- `Q105` [open-domain/far] turn=0.50 kw=0.33 comb=0.42
