# Evaluations

Reproducible, deterministic retrieval evaluation. No LLM judge, no network: every number
comes from the local embedding model and the dataset in this folder.

## Dataset `helix-core` (v1)

`datasets/retrieval.jsonl`, one case per line:

| Field | Meaning |
|---|---|
| `id` | `ret-NNN` (answerable) or `neg-NNN` (not answerable from the corpus) |
| `category` | `retrieval` or `negative` |
| `question` | What a support agent would type |
| `expected` | `[{doc, page}]`: the source pages that answer it (`page` is `null` for TXT) |
| `facts` | Short phrases that must appear in retrieved text for the answer to be supportable |

The corpus is the 8 synthetic demo documents in `app/cli/demo_docs/`. A run records the
dataset version as `1-<first 8 hex of sha256(file)>`, so edits to the file are visible.

## Metrics (means over positive cases)

| Metric | Definition |
|---|---|
| `recall_at_k` | Share of expected `(doc, page)` refs present in the top-k |
| `precision_at_k` | Share of top-k hits that are expected refs |
| `mrr` | 1 / rank of the first expected ref in the top-k (0 if none) |
| `context_recall` | Share of `facts` found (case-insensitive) in the concatenated top-k text |
| `context_precision` | Share of top-k chunks containing at least one fact |
| `negative_rejection` | Share of negatives whose best score is below the threshold (would answer "not in the knowledge base") |
| `positive_grounded` | Share of positives whose best score clears the threshold |
| `threshold_sweep` | `positive_grounded`, `negative_rejected` and their mean (`balanced`) for thresholds 0.30–0.80, step 0.05 |

Answer faithfulness, citation correctness and tool metrics need the LLM and agent; they arrive
with those milestones.

## How it runs

Each run rebuilds the corpus with the production extract → normalise → chunk → embed code for
the run's `chunk_size`/`overlap`, holds it in memory, and searches it by exact cosine.
`tests/test_evaluations.py::test_in_memory_index_matches_db_retrieval` pins this to the
pgvector path, so the numbers describe what the app retrieves.

```bash
# API: admin session, synchronous (seconds), returns the completed run
curl -X POST /api/v1/evaluations -d '{"dataset":"helix-core","config_overrides":{"top_k":5}}'

# CLI: demo org, writes results/retrieval-v1-c<size>-o<overlap>.json
cd api && uv run python -m app.cli.run_eval --chunk-size 700 --overlap 100 [--baseline]
```

`results/` holds the committed runs behind the defaults in `docs/TECHNICAL_REQUIREMENTS.md`.
