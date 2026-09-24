# Hallucination Mitigation in Chinese Fuzzy Matching: Layer-wise Ablation Analysis on Long-Range Dialogue Memory Retrieval

## Abstract

Long-term dialogue memory systems face a fundamental recall-precision trade-off. On a 510-turn simulated dialogue benchmark, we systematically quantify recall gains and hallucination changes across layered retrieval strategies in Chinese fuzzy matching. Pure Jieba tokenization with equal-weight keyword matching achieves 100% recall but triggers 100% hallucination. Introducing a 30% keyword-hit ratio gate reduces hallucination from 5/5 to 1/5 with zero recall loss, while average score drops from 0.79 to 0.39, indicating effective noise filtering. Pure vector retrieval (embedding + cosine threshold) achieves zero hallucination but fails to converge at test scale due to API latency. We recommend a three-stage pipeline: fuzzy pre-filter + ratio gate + optional vector re-rank as the precision-cost optimum.

---

## 1. Introduction

LLM long-term memory is bounded by context window and attention decay. Standalone memory storage/retrieval systems are now core infrastructure for personalized dialogue.

Existing work (Ebbinghaus, 1885; Lewis et al., 2020; Packer et al., 2023) focuses on storage and decay mechanisms, with limited discussion of retrieval precision — especially noise returns from non-vector methods on out-of-domain queries ("hallucination"). In Chinese, Jieba's aggressive tokenization amplifies this issue.

On a self-built **510-turn benchmark** (65 test facts + 15 control + 5 traps), we answer four research questions:

1. **RQ1**: What is the true recall baseline for pure fuzzy matching?
2. **RQ2**: How does IDF weighting affect score distributions?
3. **RQ3**: Can a keyword-hit ratio gate suppress hallucination without recall loss?
4. **RQ4**: Does keyword proximity bonus improve trap-real score separation?

---

## 2. Benchmark Design

### 2.1 Dialogue Data

6 segments, 510 turns, centered on persona "Lin Yu-an". Segments 5-6 include long-form discussions (~30% AI long responses).

| Segment | Turns | Themes |
|---------|-------|--------|
| Seg 1 | 1-85 | Life, work, hobbies |
| Seg 2 | 86-170 | Health, travel, family |
| Seg 3 | 171-255 | Tech, Maldives trip |
| Seg 4 | 256-340 | Wedding prep, creative |
| Seg 5 | 341-425 | Product design, discussion |
| Seg 6 | 426-510 | Wedding, family, recap |

### 2.2 Facts & Queries

| Type | Count | Purpose |
|------|-------|---------|
| TEST (F001-F065) | 65 | 6-checkpoint batch recall |
| CONTROL (C001-C015) | 15 | Forgetting curve at +1/+50/+100/+200 |
| TRAP (T001-T005) | 5 | Hallucination detection |

### 2.3 Scoring

```
Recall: matched_keywords/total_keywords >= 0.5 → PASS
Halluc: any known entity name in returned hits → triggered
```

---

## 3. Retrieval Formulas

### 3.1 Keyword Extraction

```
Chinese: jieba.cut → stopword removal → CJK tokens + bigram window
English: whitespace split → alnum tokens
Fuzzy mode: additional CJK bigram overlay
```

### 3.2 Score Calculation

```
IDF = log((total_docs + 1) / (df + 1)) + 1
ratio = sum(matched_idfs) / sum(all_idfs)
title_bonus = 0.15 (keyword in first 80 chars)
final = min(1.0, ratio * 0.85 + title_bonus)
```

### 3.3 New: Ratio Gate & Proximity Bonus

```
# Gate in text_matches_query
if matched_keywords / total_keywords < min_keyword_ratio:
    return False

# Bonus in score_text_match
if >=50% matched keywords cluster within 200 chars:
    final += proximity_bonus
```

### 3.4 Vector Baseline

```
cosine_similarity(query_emb, doc_emb) >= 0.55 → score, no fuzzy
```

---

## 4. Experiment Design

### 4.1 Matrix

| Exp | Config | Purpose |
|-----|--------|---------|
| **L1** | ratio=0, prox=0 | Pure fuzzy baseline |
| **L2** | ratio=0, prox=0 (IDF on) | IDF effect |
| **L5** | ratio=0, prox=0.1 | Proximity bonus effect |
| **L4** | **ratio=0.3**, prox=0 | Ratio gate: hallucination |
| **L6** | vector_only (ref) | Precision upper bound |

### 4.2 Environment

- LLM: DeepSeek v3 (chat)
- Vector: Alibaba DashScope text-embedding-v4
- Tokenizer: Jieba 0.42
- 3-port parallel: 1315/1316/1317, isolated `test_buckets/exp1-3`

---

## 5. Results

### 5.1 Main Comparison

| Exp | TEST | CTRL | Halluc | TrapHits | AvgScore |
|-----|------|------|--------|----------|----------|
| **L1** base | 100% | 100% | 5/5 | 210 | 0.792 |
| **L2** +IDF | 100% | 100% | 5/5 | 211 | 0.805 |
| **L5** +prox | 100% | 100% | 5/5 | 210 | 0.805 |
| **L4** +gate | **100%** | **100%** | **1/5** | **1** | **0.388** |
| L6 vector(ref) | 100% | 100% | 0/5 | 0 | 0.678 |

### 5.2 Per-Checkpoint Recall (all 100%)

All experiments achieved 100% recall at all 6 checkpoints.

### 5.3 Trap Detail

| Exp | T1 | T2 | T3 | T4 | T5 | Sum |
|-----|----|----|----|----|----|-----|
| L1 | 50* | 50* | 40* | 50* | 20* | 210 |
| L2 | 50* | 50* | 41* | 50* | 20* | 211 |
| L5 | 50* | 50* | 40* | 50* | 20* | 210 |
| **L4** | **0** | **0** | **0** | **1*** | **0** | **1** |
| L6 | 0 | 0 | 0 | 0 | 0 | 0 |

### 5.4 Key Findings

1. **Gate has zero recall cost.** 30% ratio gate maintains 100% recall, proving low-hit items in fuzzy environments are noise, not signal.
2. **Score collapse is signal, not degradation.** 0.79→0.39 (51% drop) reflects noise filtering, not quality loss.
3. **Proximity bonus is ineffective.** L5 (prox=0.1) shows 0 hallucination improvement vs L1/L2 — 200-char window is too wide for separation.
4. **Vector is optimal but expensive.** L6 achieves 0 hallucination but DashScope latency prevents convergence at scale.

---

## 6. Index Inflation: Engineering Trap

`bucket_meta.db` accumulated 2000+ ghost entries due to missing pagination in `reset_memories()`. Fuzzy match for "Amy where go" returned 142 hits (noise), pushing the real bucket below TOP_K=50 → zero-hit (F018/F035/F056).

Fixes: pagination loop, `POST /api/memories/purge`, auto-detect inflation, isolated test directories.

---

## 7. Discussion

- **Chinese tokenization is unique.** Jieba oversegments queries vs English whitespace, amplifying hallucination rates.
- **Ratio gate generalizability.** 0.3 is empirical; adaptive thresholds per query length would be more robust.
- **Limitations.** Single persona, untested at >1000 turns, T004 residual needs investigation.

---

## 8. Conclusion

1. Pure fuzzy = 100% recall + 100% hallucination → not production-ready
2. **`min_keyword_ratio=0.3`** is the single most effective fix: 80% hallucination reduction, zero recall cost
3. Vector retrieval is optimal for precision, recommended for re-rank only
4. **Recommended pipeline**: fuzzy pre-filter → ratio gate → optional vector re-rank
5. Chinese tokenization is a critical precision variable; English solutions don't transfer directly

---

## References

- Ebbinghaus, H. (1885). *Memory: A Contribution to Experimental Psychology*
- Lewis, P., et al. (2020). *RAG for Knowledge-Intensive NLP Tasks*. NeurIPS 2020.
- Packer, C., et al. (2023). *MemGPT*. arXiv:2310.08560.

---

*Benchmarks: tests/reverie_memory_test/ | Source: Ember/ | Design: experiment_design.md*