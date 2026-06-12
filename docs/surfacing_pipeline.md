# Surfacing Pipeline

Unified mental model for how Reverie surfaces memories into chat context.  
**Entry hub:** `BucketManager.search_for_surfacing()` → `ChainSurfacing.surfacing_search()`.

Related modules: `card_surfacing.py`, `chain_surfacing.py`, `narrative_window.py`, `topic_mixer.py`, `knowledge_engine.py`, `surface_state.py`, `ref_resolver.py`.

---

## Overview diagram

```mermaid
flowchart TD
    subgraph entry [Entry points]
        CE[chat_engine._memory_context]
        BR[POST /api/breath query path]
        MS[memory_service / server MCP]
    end

    subgraph pre [Per-turn prep — chat only]
        TM[topic_mode.resolve_topic_mode]
        QI[classify_query_intent]
        NW[select_narrative_window]
        SS[surfacing_session dict]
    end

    subgraph hub [Unified surfacing hub]
        SFS[BucketManager.search_for_surfacing]
        CSS[ChainSurfacing.surfacing_search]
    end

    subgraph primary [Primary path — chains enabled]
        SFT[ChainSurfacing.surface_from_topics]
        CSP[CardSurfacing.surface_with_policy]
        LEG[Legacy chain modes]
    end

    subgraph fallback [Fallback ladder]
        FUZZ[active_memory_query fuzzy scan]
        REF[surfacing_search_with_refs]
        VEC[vector_primary / hybrid_search]
    end

    subgraph separate [Separate pipelines — not auto-chat]
        BREATH_W[breath no-query weight pool]
        WAND[topic_mixer.run_wander]
        KNOW[knowledge_engine.query_*]
    end

    CE --> TM
    CE --> QI
    QI --> NW
    NW --> SS
    CE --> SS
    SS --> SFS
    BR --> SFS
    MS --> SFS

    SFS --> CSS
    CSS --> SFT
    SFT -->|cards exist| CSP
    SFT -->|no card hits| LEG
    CSS -->|no chain hits| FUZZ
    FUZZ -->|no hits| REF
    REF --> VEC

    BREATH_W -.->|decay score only| BREATH_W
    WAND -.->|MCP /api/wander| WAND
    KNOW -.->|tech/discussion API| KNOW
```

---

## Pluggable scorers (mental model)

Each surfacing layer scores candidates with the same *shape* `(query, artifact, config) → int | float`, but different artifacts:

| Layer | Module | Scores | Artifact |
|-------|--------|--------|----------|
| **Card** | `card_surfacing` | `_score_card`, `_score_card_title_labels` | memory cards + label index |
| **Chain node** | `chain_surfacing` | `_score_node_for_query`, `_rank_nodes_by_query` | chain nodes via topic index |
| **Bucket** | `bucket_manager` | decay / BM25+cosine fusion | raw buckets |
| **Wander** | `topic_mixer` | softmax(interest) on seed embeddings | synthetic query vector |
| **Knowledge** | `knowledge_engine` | BM25 + embedding + recency | knowledge buckets |

Shared matching utilities live in `memory_match` (`text_matches_query`, `keywords_for_search`, `resolve_surfacing_match_mode`).  
Query *intent* (detail / retrospective / continuation / …) is classified once per turn via `classify_query_intent()` in `chain_surfacing.py` and stored in `surfacing_session.query_intent`.

Policy (which scorer wins, popup vs silent, layer 1 vs 2) is **not** in the scorers — it lives in `CardSurfacing.surface_with_policy()` and `surface_state.py`.

---

## When each path fires

### 1. Chat auto-surface (`chat_engine._memory_context`)

Fires on every user message when `surfacing.auto_surface_on_message` (or per-conversation `auto_surface`) is true.

Sequence:

1. **Topic mode** (`topic_mode`) — `fresh_page` clears continuity/state; `memory_thread` restricts to archived card hits; may skip cards on light openings.
2. **Query intent** — `classify_query_intent()` (cached in session).
3. **Narrative window** — `select_narrative_window()` sets before/after node expansion (heuristic-first, optional LLM micro-call). Written to `surfacing_session.narrative_window`.
4. **Live chain tail** — `live_chain` may prepend in-flight dialogue (not memory_thread).
5. **Hub search** — `bucket_mgr.search_for_surfacing()` unless cards skipped.
6. **Injection** — `_format_surfacing_line()`, score floors, popup refs, continuity anchor update.

Also: **seed injection** (`_get_seed_injection`) runs before memory context for new conversations with seeded cards.

### 2. `BucketManager.search_for_surfacing` (Path B hub)

Used by chat, breath (legacy search branch), memory_service, server MCP.

If `chains.enabled`:

1. `ChainSurfacing.surfacing_search()` tries chain/card path first.
2. On miss: fuzzy `active_memory_query` (when `surfacing_fuzzy_fallback`).
3. On miss: `surfacing_search_with_refs` → ref buckets or vector/hybrid bucket search.

If chains disabled: skips straight to ref/vector fallback.

### 3. `ChainSurfacing.surface_from_topics`

Router inside chain surfacing:

| Condition | Path |
|-----------|------|
| Cards enabled (`CardSurfacing.enabled`) | **`CardSurfacing.surface_with_policy`** — primary v3 path |
| `extraction_sort == timeline` | `_surface_timeline` — multi-node timeline pack |
| `extraction_sort == narrative` | `_surface_narrative` — anchor + narrative window |
| `extraction_sort == by_topic` | `_surface_by_topic` — legacy per-topic excerpts |

Card path returns at most **one** hit to the caller; timeline/narrative idem unless timeline_tail appended.

### 4. `CardSurfacing.surface_with_policy`

Layered policy engine (popup, persist, topic switch). Priority (first match wins):

1. `fresh_page` topic mode → empty
2. Greeting + no state → `timeline_tail_hits`
3. `memory_thread` + strong title match → `pack_narrative_resume`
4. Layer-2 + persisted group state → `pack_group_layer1(layer2=True)`
5. Topic still active, no switch → silent `persisted` hit
6. Topic switch detected → clear state, continue
7. Fuzzy segment group → `pack_group_layer1`
8. Scored card match → pull adjacent / retrospective / resume
9. Continuation + continuity anchor → chain card continuity
10. Stale state → clear

Uses `chain_surfacing` intent helpers for pull mode and continuation gating. Reads `surfacing_session.query_intent` when present (avoids duplicate classification).

### 5. `narrative_window`

**Not a retrieval path** — only sizes the node window for chain narrative surfacing and chat injection notes.

- Resolved via `narrative_window_bounds()` → session `narrative_window` or config defaults.
- Heuristic rules in `try_heuristic_window()`; ambiguous turns may call LLM (`select_narrative_window`).
- Only active when `chains.extraction_sort == narrative`.

### 6. Breath endpoint (`POST /api/breath`)

| Request | Mode | Pipeline |
|---------|------|----------|
| No `query` | `surfacing` | **Weight pool** — decay-engine score over unresolved buckets (legacy path A). **Not** chain/card surfacing. |
| `query` + `use_active_query=true` (default) | `query` | `active_memory_query` — user-initiated fuzzy scan (探寻). |
| `query` + `use_active_query=false` | `search` | `search_for_surfacing` — same hub as chat (Path B). |

Chat does **not** use breath directly; it mirrors Path B via `search_for_surfacing`.

### 7. `topic_mixer` (wander)

**Separate serendipity pipeline** — not part of auto-surface.

- Entry: MCP `wander` tool, `POST /api/wander`.
- Samples high-interest idle buckets → mixed embedding → `search_by_vector`.
- Annotations: `[wander:seed_ids]` by caller.

### 8. `knowledge_engine`

**Separate knowledge base** — tech + discussion domains.

- Entry: API / server tools (`query_tech`, `query_discussion`).
- Scores knowledge/dynamic buckets with BM25 + optional embeddings.
- Does not participate in persona memory surfacing or `search_for_surfacing`.

---

## Priority / precedence

### Cross-pipeline

| Situation | Winner |
|-----------|--------|
| Chat message with auto_surface | `search_for_surfacing` hub (chain/card → fuzzy → vector) |
| Chat `memory_thread` mode | Archived card hits only; live tail suppressed |
| Chat `fresh_page` | No memory surfacing; persona/fresh injection |
| Breath without query | Decay weight pool (unrelated to chain hub) |
| Wander / knowledge queries | Independent tools |

### Within `surfacing_search`

1. Card policy hits (`surface_from_topics` via cards)
2. Legacy chain mode (timeline / narrative / by_topic)
3. Fuzzy chain scan (`active_memory_query` + pack)
4. Ref mention → chain ref or bucket resolve
5. Vector primary or hybrid bucket search

### Within `surface_with_policy`

See numbered list in §4 above. **Fresh keyword match beats stale continuity** in `_surface_narrative` (`_find_best_anchor` before continuation bridge).

### Score floors (chat)

- Default: `surfacing.min_retrieval_score` / `min_cosine`
- Card hits: `min_card_retrieval_score` (lower floor)
- Persisted / group / live / narrative_resume: floor 0

---

## Session fields (`surfacing_session`)

Built in `chat_engine._memory_context` per turn:

| Field | Source |
|-------|--------|
| `recent_turns` | Conversation buffer |
| `continuity` | Prior turn anchor (chain/card) |
| `surface_state` | Persisted layer-1 state (`surface_state.py`) |
| `message_count` | Turn index |
| `topic_mode` | `resolve_topic_mode` |
| `narrative_window` | `select_narrative_window` |
| `query_intent` | `classify_query_intent` |
| `_surface_policy` | Written by `CardSurfacing.surface_with_policy` (popup/state side effects) |

---

## Config knobs (quick reference)

| Key | Effect |
|-----|--------|
| `surfacing.auto_surface_on_message` | Chat auto-surface master switch |
| `chains.enabled` | Gate chain hub |
| `chains.extraction_sort` | `narrative` / `timeline` / `by_topic` |
| `cards.enabled` | Gate card policy path |
| `chains.narrative_window_ai_select` | LLM vs heuristic-only window |
| `chains.surfacing_fuzzy_fallback` | Fuzzy scan before vector fallback |
| `surfacing.retrieval_mode` | `vector_primary` vs hybrid in ref fallback |

Externalized chain query patterns: `surfacing.query_patterns` and `chains.surfacing.query_patterns` (T7).

---

## Tests

| Script | Covers |
|--------|--------|
| `python test_surface_policy.py` | Card policy scenarios (layer, popup, modes) |
| `pytest tests/test_golden_retrieval.py` | Bucket/card matching regression corpus |
| `pytest tests/test_narrative_window.py` | Window heuristics + AI select |
