# Ember 检索评测（沈砚语料）

检索器：`search_cards_hybrid`
记忆库：`F:\AI_Sandbox\Reverie-v1\Ember\test\data-memory-lab-qa-fine` · 卡片 279 · 自动评分 105 题（联想 20 题改手动，不进总分）
cutoff：只搜 `node_end` 早于提问点的卡。
窗口 = top-k 卡片正文；`combined = 0.5 * turn + 0.5 * keyword`。
L1 切片覆盖（金标原文在提问前可见卡里）：**105/105 (100.0%)**

## top-k

| k | combined | 轮次 | 词组 | 满分 | ≥0.5 |
|---:|---:|---:|---:|---:|---:|
| 3 | 48.1% | 12.7% | 62.6% | 9/105 | 73/105 |
| 20 | 65.3% | 34.1% | 77.1% | 26/105 | 94/105 |

## 题型 @k=3

| 题型 | n | combined | 轮次 | 词组 |
|---|---:|---:|---:|---:|
| multi-hop | 26 | 44.7% | 9.1% | 80.4% |
| open-domain | 25 | 39.9% | 12.0% | 67.9% |
| single-hop | 29 | 60.1% | 24.1% | 96.0% |
| temporal | 25 | 46.0% | 4.0% | 0.0% |

## 距离 @k=3

| 分层 | n | combined |
|---|---:|---:|
| near <30k | 14 | 54.2% |
| mid 30k–80k | 50 | 56.3% |
| far >80k | 41 | 36.1% |

## 联想（全词命中才算通过，不进总分）

Q106–Q125 共 20 题。必中词组全部命中才算通过；可选组不挡。

| k | 通过 | 词组命中 |
|---:|---:|---:|
| 3 | 7/20 (35.0%) | 26/65 |
| 20 | 13/20 (65.0%) | 53/65 |

@k=3 通过：Q109 Q111 Q112 Q115 Q116 Q123 Q125
@k=3 未过：Q106 Q107 Q108 Q110 Q113 Q114 Q117 Q118 Q119 Q120 Q121 Q122 Q124

### combined < 0.5 @k=3（32）

- `Q018` [single-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q027` [single-hop/near] turn=0.00 kw=0.33 comb=0.17
- `Q031` [temporal/mid] turn=0.00 kw=0.00 comb=0.00
- `Q034` [temporal/far] turn=0.00 kw=0.00 comb=0.00
- `Q036` [temporal/far] turn=0.00 kw=0.00 comb=0.25
- `Q056` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q057` [multi-hop/far] turn=0.00 kw=0.00 comb=0.00
- `Q059` [multi-hop/far] turn=0.00 kw=0.71 comb=0.36
- `Q061` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q065` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q066` [multi-hop/far] turn=0.00 kw=0.71 comb=0.36
- `Q068` [multi-hop/mid] turn=0.00 kw=0.50 comb=0.25
- `Q069` [multi-hop/far] turn=0.00 kw=0.80 comb=0.40
- `Q070` [multi-hop/far] turn=0.00 kw=0.60 comb=0.30
- `Q071` [multi-hop/far] turn=0.00 kw=0.50 comb=0.25
- `Q074` [multi-hop/far] turn=0.00 kw=0.91 comb=0.45
- `Q075` [multi-hop/far] turn=0.00 kw=0.75 comb=0.38
- `Q078` [multi-hop/far] turn=0.00 kw=0.83 comb=0.42
- `Q079` [multi-hop/far] turn=0.00 kw=0.57 comb=0.29
- `Q082` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q083` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q087` [open-domain/far] turn=0.00 kw=0.64 comb=0.32
- `Q089` [open-domain/far] turn=0.00 kw=0.75 comb=0.38
- `Q090` [open-domain/far] turn=0.00 kw=0.50 comb=0.25
- `Q091` [open-domain/far] turn=0.00 kw=0.43 comb=0.21
- `Q093` [open-domain/far] turn=0.00 kw=0.20 comb=0.10
- `Q094` [open-domain/far] turn=0.00 kw=0.71 comb=0.36
- `Q096` [open-domain/mid] turn=0.00 kw=0.57 comb=0.29
- `Q098` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
- `Q100` [open-domain/far] turn=0.00 kw=0.53 comb=0.26
- `Q101` [open-domain/far] turn=0.00 kw=0.80 comb=0.40
- `Q105` [open-domain/far] turn=0.00 kw=0.00 comb=0.00
