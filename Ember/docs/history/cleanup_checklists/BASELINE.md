# Cleanup baseline — 2026-09-24

Branch: `temp/fix-zero-hit`  
Git tag: `cleanup-baseline-20260924`

## Golden regression (`python test/golden_regression.py`)

| Method | Pass |
|--------|------|
| `bucket_search` | 8/8 |
| `active_query` | 2/2 |
| `card_match` | 3/3 |
| **Total** | **13/13** |

Post–bucket retirement target: run only `card_match` at **13/13** (after E3 migrates seeds).

## Recall eval (`python test/run_ember_recall_eval.py --k 1,3,5,10,20 --out-name cleanup_baseline`)

Store: `test/data-memory-lab` · 57 cards · 105 scored questions

| k | combined | turn | keyword |
|---:|---:|---:|---:|
| 1 | 50.0% | 33.9% | 53.1% |
| 3 | 66.2% | 49.9% | 67.1% |
| 5 | 74.4% | 58.4% | 74.2% |
| 10 | 84.4% | 73.2% | 81.3% |
| 20 | 93.2% | 88.2% | 82.3% |

- L1 slice coverage: **104/105 (99.1%)**
- Full report: `test/output/corpus_qa/cleanup_baseline.md`

Acceptance band (plan): `combined@3` / `combined@20` within **±0.5pt** of this baseline.

## API envelope (wrapper)

All sampled routes return top-level: `success`, `data`, `error`.

| Route | `data` top-level keys | Notes |
|-------|------------------------|-------|
| `GET /api/health` | `status` | 200 without auth |
| `GET /api/status` | `version`, `buckets`, `decay_mode`, `embedding_enabled`, `buckets_dir`, `lab_store`, `subjective_time`, `using_env_password`, `config_summary` | |
| `GET /api/memories?limit=5` | `items`, `next_cursor`, `has_more`, `total` | |
| `GET /api/cards?limit=5` | `cards` (auth required) | item keys: `id`, `title`, `summary`, `category`, `timeline_order`, `topic_labels` |
| `GET /api/network` | graph object (auth required) | keys: `nodes`, `edges`, `layout`, `meta` |

### `GET /api/memories` item keys (baseline)

`id`, `name`, `domain`, `type`, `chain_id`, `node_index`, `valence`, `arousal`, `importance`, `pinned`, `immutable`, `resolved`, `score`, `last_active`, `custom_scores`, `source`, `content`, `content_preview`, `tags`, `ref`, `parent_id`, `chunk_index`, `chunk_count`, `mode`, `project_id`

## Data directory (`core/buckets/`)

| Path | Count / size |
|------|----------------|
| `cards/*.json` | 214 |
| `cards/*.lock` | 420 |
| `cards/_slice_cache/` | 101 |
| `chains/` entries | 60 |
| `labels/` entries | 998 |
| `groups/` entries | 21 |
| `dynamic/*.md` | 0 (9720 `.lock` files present) |
| `archive/*.md` | 0 |
| `bucket_meta.db` | 2,211,840 bytes |
| `embeddings.db` | 212,992 bytes |
| `ember_embeddings.db` | 5,038,080 bytes |
| `ripple_embeddings.db` | 16,384 bytes |
| `dehydration_cache.db` | 12,288 bytes |

## Frontend build

`cd frontend && npm run build` — **success** (2026-09-24)

## API startup

`python api.py` on `:1315` — startup complete, no Traceback in log.
