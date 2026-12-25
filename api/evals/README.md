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

## Dataset `helix-retrieval-v2` (CLI only)

A harder, deterministic retrieval benchmark. **It is a fictional portfolio benchmark**: two
invented retailers, synthetic documents and hand-written labels. It is not representative of
any real enterprise workload and its numbers are not a claim about one.

### Corpus

`corpus/v2/`, listed in `corpus/v2/manifest.json` (`{id, tenant, file, status, language}`):

| Tenant | Documents | Languages | Statuses |
|---|---|---|---|
| `bricklore` (European building-materials retailer, EUR) | 27 (01–08 are copies of the demo docs) | en | 25 `READY`, 1 `FAILED`, 1 `PROCESSING` |
| `kanok` (Thai building-materials retailer, THB) | 8 | 6 th, 2 en | 8 `READY` |

36 files: 35 documents (57,788 bytes of text) and the manifest (6,815 bytes). `*.pdf.txt` files are rendered to PDF
by `app.cli.pdf.text_pdf` before extraction, so they go through the PDF path. Every Kanok document
starts with the synthetic-document disclaimer in English and Thai. Documents 26 and 27 are long
so that chunk sizes of 400 and 700 tokens give different chunk sets
(`test_chunk_sizes_above_400_tokens_still_differ`). Only those two differ: the other 33
documents chunk identically at 400/60 and 700/100, 22 of 35 are identical at 200/30 and 400/60,
and every Kanok document is one chunk in all three settings (8 chunks in its pool). So the three
settings are close by construction, and the Kanok numbers rest on a pool smaller than the depth.

### Cases

`datasets/retrieval-v2.jsonl`, 178 cases, canonical JSON lines (`json.dumps(row, ensure_ascii=False)`):

| Field | Meaning |
|---|---|
| `id` | `v2-<category code>-NNN` |
| `category` | one of the ten below |
| `language` | `en`, `th` or `mixed` (the query's language) |
| `tenant` | the organisation the query runs as; only its `READY` documents are searchable |
| `query` | what a support agent would type |
| `relevant` | `[{doc, grade, evidence}]`: grade 2 = answers it, 1 = partly or supporting; `evidence` is a verbatim phrase from that document |
| `hard_negatives` | documents that look relevant but do not answer it |
| `excluded` | `[{doc, evidence}]`: documents that hold the answer but must never be returned (other tenant, or not `READY`) |
| `note` | why the case exists |

| Category | Cases | What it tests |
|---|---|---|
| `exact_match` | 20 | codes, SKUs, numbers that appear verbatim |
| `semantic` | 22 | the answer uses different words from the query |
| `paraphrase` | 17 | the same need asked another way |
| `multi_doc` | 15 | the answer needs two or more documents |
| `disambiguation` | 18 | near-identical products (two adhesives, two cements, two blocks) |
| `metadata` | 12 | the answer is only in a superseded, `FAILED`, `PROCESSING` or other-tenant document |
| `hard_negative` | 17 | a lure document shares the query's words |
| `thai` | 27 | Thai and mixed Thai-English queries on the Kanok tenant |
| `boundary` | 13 | facts near chunk boundaries and in long documents |
| `no_answer` | 17 | not answerable from the tenant's documents |

By language: 145 en, 27 th, 6 mixed. By tenant: 132 bricklore, 46 kanok. 23 cases have no
relevant document (17 `no_answer`, 6 `metadata`); 189 relevance labels (180 grade 2, 9 grade 1);
53 cases name hard negatives, 12 name excluded documents.

### Labels and their checks

Labels were written by hand against the documents and then checked by
`tests/test_retrieval_benchmark.py`: every reference is in the manifest and every corpus file is
listed; each `evidence` phrase is in its document (after NFKC) and survives chunking at the
default settings; each relevant document is searchable by the case's tenant; no `excluded`
document is ever searchable; hard negatives are searchable and do not contain the evidence; ids
and queries are unique; the file is canonical.

### Version

`version = "2-" + sha256[:8]`, where the sha256 covers the case file, the manifest and every
corpus file (each hashed as name, length, bytes). One changed corpus byte changes the version
(`test_checksum_covers_dataset_manifest_and_corpus`). Each result's `config` also records:

| Field | What it is |
|---|---|
| `threshold`, `depth`, `top_k`, `sweep`, `chunk_size`, `overlap`, `chunks`, `embedding_model` | the settings the run used |
| `code_sha256` | every app module the benchmark imports (`benchmark.CODE_FILES`, sorted: PDF rendering, the seed page break, settings, embedding, extraction, normalising, chunking, the eval runner, metrics and the benchmark), each hashed as path and bytes |
| `model_sha256` | every file of the snapshot the embedding model was loaded from, recursively, by path relative to the snapshot, links followed but kept inside the model cache; not other revisions, other models or cache bookkeeping |
| `platform` | OS and CPU (`platform.system()-platform.machine()`) |
| `versions` | Python and the score-relevant libraries (fastembed, numpy, onnxruntime, pypdf, tokenizers), read from the running environment |

### Metrics

`doc` below is a document (filename); ranks are over the top 10 (`DEPTH`), the product's
`top_k` is 5. All means are over the cases in the family named.

| Metric | Definition |
|---|---|
| `doc_recall@k` (k = 1, 3, 5, 10) | share of relevant documents with a chunk in the top k |
| `evidence_recall@k` | share of relevant documents whose evidence phrase is in one of that document's chunks in the top k |
| `kept_doc_recall@5` | `doc_recall@5` counting only hits with score ≥ threshold (what `search_knowledge` passes to the model) |
| `mrr@10` | 1 / rank of the first relevant chunk (0 if none in the top 10) |
| `ndcg@5`, `ndcg@10` | gain 2^grade − 1, log2 discount; a document gains once, at its first rank |
| `chunk_precision@5` | share of returned top-5 chunks from a relevant document |
| `doc_precision@5` | share of distinct top-5 documents that are relevant |
| `grounded` | the best relevant hit in the top 5 has score ≥ threshold |
| `hard_negative_outranks` | a hard negative ranks above every relevant document |
| `chance_doc_recall@k` | expected `doc_recall@k` of a random ranking of the tenant's searchable chunks |
| `false_positive` (no-answer) | best score ≥ threshold: the product would answer instead of saying "not in the knowledge base" |
| `found@5`, `missed@5` (counts) | answerable cases with at least one, or no, relevant document in the top 5 |
| `lure_top1` (no-answer) | the top hit is one of the case's hard negatives |

Raw scores meet the threshold (`>=`, as in `search_knowledge`), in the per-case flags and in the
sweep; the 4-decimal scores in the file are for display. Summary means are over the rounded
per-case metrics, so each summary can be recomputed from the file's own case rows
(`test_committed_summaries_reconcile_with_their_cases`).

Summary families are kept apart: `positives`, `no_answer`, `hidden_answer` (metadata cases with
no relevant document) and `hard_negatives` cover **readable** queries only; these are the
headline numbers. `unreadable_queries` covers queries whose tokens are all `[UNK]` for the
embedding model (24, all Thai), with their own `positives`, `no_answer` and `hidden_answer`
outcomes, `answerable`/`unanswerable` counts and the number of distinct encodings.
`all_cases` repeats the families over readable and unreadable queries together, labelled as
such. `threshold_sweep` compares grounded readable positives with rejected readable no-answer
and hidden-answer cases for thresholds 0.30–0.80. `isolation.unfiltered_foreign_cases` counts cases
whose top 10 would include another tenant's or a non-`READY` chunk if the filters were removed.

### How it runs

The CLI builds the corpus with the production extract → normalise → chunk → embed code, holds
it in memory and searches it by exact cosine with the tenant and `READY` masks. No database, no
network, no model calls beyond the local embedding.
`test_in_memory_benchmark_matches_db_retrieval` uploads all 35 documents into two orgs and checks that
`rag.retrieve` returns the same top-10 texts and scores (±1e-4) for every case.

```bash
cd api && uv run --offline python -m app.cli.run_benchmark --chunk-size 400 --overlap 60 --threshold 0.60
# writes results/retrieval-v2-c400-o60.json; same for 200/30 and 700/100
```

The output has no timestamps, so a rerun on the same inputs and platform writes the same file
(`test_benchmark_is_reproducible_and_isolated`).

**Platforms.** The committed results come from Linux aarch64, in the `devagent-gates` image with
no network (`benchmark.RESULTS_PLATFORM`). Scores are not bit-identical across platforms: the same
model files, library versions and text give scores that differ by up to 1.3e-3 on macOS arm64
(median 2e-4), and 29–30 of 178 cases change their top-10 order. The tests are split:

| Test | Where it runs | What it checks |
|---|---|---|
| `test_committed_result_matches_this_benchmark[*]` | every platform, all three files | dataset version and checksum, every `config` field above against this checkout's settings, code, loaded model and libraries (Python to major.minor; the patch release is not pinned by `.python-version`) |
| `test_committed_summaries_reconcile_with_their_cases[*]` | every platform, all three files | each summary and group equals what its case rows add up to |
| `test_committed_scores_reproduce_exactly[*]` | Linux aarch64 only; **reported as SKIPPED elsewhere** | a fresh run is byte-identical to each committed file |

So on macOS, or on the GitHub `ubuntu-latest` (x86_64) runner, a score change from an unhashed
cause shows up as 3 skipped tests, not as a pass. To regenerate the files, run the CLI in the
`devagent-gates` image with no network and only `api/evals/results` writable.

**Mutation check.** `api/evals/mutation/` holds a harness that applies 18 deliberate regressions,
each in its own temporary copy of `api/`, and checks that the test written for each one fails
through an assertion. The strict score mutation needs Linux aarch64 and is reported as SKIPPED
elsewhere. See `api/evals/mutation/README.md`. `results/retrieval-v2-mutation-check.txt` is the
historical 2026-12-25 record, made before the harness existed.
