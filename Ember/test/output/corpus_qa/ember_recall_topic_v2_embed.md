# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`f:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-topic-v2` · 卡片 363 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 1 | 41.0% | 24.3% | 57.8% | 20/105 | 45/105 |
| 3 | 56.0% | 36.6% | 75.4% | 30/105 | 66/105 |
| 5 | 63.0% | 45.2% | 80.8% | 37/105 | 72/105 |
| 10 | 70.5% | 53.9% | 87.1% | 44/105 | 80/105 |
| 20 | 79.1% | 65.9% | 92.4% | 56/105 | 90/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 53.9% | 30.4% | 77.3% |
| open-domain | 25 | 41.9% | 18.0% | 65.9% |
| single-hop | 29 | 63.2% | 48.3% | 78.2% |
| temporal | 25 | 63.9% | 48.0% | 79.7% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 60.7% |
| mid 30k–80k | 50 | 62.2% |
| far >80k | 41 | 46.9% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 1 | 3/20 (15.0%) | 21/65 |
| 3 | 4/20 (20.0%) | 27/65 |
| 5 | 6/20 (30.0%) | 34/65 |
| 10 | 8/20 (40.0%) | 42/65 |
| 20 | 8/20 (40.0%) | 46/65 |

@k=3 通过：Q111 Q112 Q123 Q125
@k=3 未过：Q106 Q107 Q108 Q109 Q110 Q113 Q114 Q115 Q116 Q117 Q118 Q119 Q120 Q121 Q122 Q124

### combined < 0.5 @k=3（39）

- `Q001` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q002` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q005` [single-hop/mid] turn=0.00 kw=0.33 comb=0.17
- `Q008` [multi-hop/mid] turn=0.00 kw=0.67 comb=0.33
- `Q009` [single-hop/mid] turn=0.00 kw=0.00 comb=0.00
- `Q025` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q026` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q027` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q028` [single-hop/near] turn=0.00 kw=0.00 comb=0.00
- `Q031` [temporal/mid] turn=0.00 kw=0.33 comb=0.17
- `Q038` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q040` [temporal/near] turn=0.00 kw=0.00 comb=0.00
- `Q042` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q049` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q057` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q059` [multi-hop/far] turn=0.20 kw=0.71 comb=0.46
- `Q065` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q067` [multi-hop/mid] turn=0.00 kw=0.75 comb=0.38
- `Q068` [multi-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q069` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q074` [multi-hop/far] turn=0.17 kw=0.82 comb=0.49
- `Q075` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q079` [multi-hop/far] turn=0.00 kw=0.57 comb=0.29
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.67 comb=0.33
- `Q087` [open-domain/far] turn=0.00 kw=0.21 comb=0.11
- `Q089` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q090` [open-domain/far] turn=0.00 kw=0.25 comb=0.12
- `Q091` [open-domain/far] turn=0.00 kw=0.57 comb=0.29
- `Q093` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q095` [open-domain/near] turn=0.00 kw=0.67 comb=0.33
- `Q096` [open-domain/mid] turn=0.00 kw=0.57 comb=0.29
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q099` [open-domain/far] turn=0.33 kw=0.50 comb=0.42
- `Q100` [open-domain/far] turn=0.00 kw=0.29 comb=0.15
- `Q101` [open-domain/far] turn=0.00 kw=0.60 comb=0.30
- `Q105` [open-domain/far] turn=0.00 kw=0.33 comb=0.17
