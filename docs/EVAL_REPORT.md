# HELIX AI: Evaluation Report

This report covers what HELIX AI measures and how. It gives the numbers measured so far, and says what has **not** been measured. Every figure names its source: a committed results file under `api/evals/results/` or an evidence entry in [PROGRESS.md](PROGRESS.md). Nothing here is estimated.

**Status (2026-12-23).** Retrieval is measured in full and is reproducible. The answer suite has now run in full against a real free model (`df57d3a6`: all 24 cases, committed). The agent suite has not: that run stopped on the free quota after 8 of 22 agent cases, and the only full agent-suite numbers come from one stored run with no committed results file. Read the results with that in mind. Since 2026-12-24 a harder retrieval benchmark (v2, §4.3) also runs locally at $0; it shows weaknesses v1 could not: no threshold separates answerable from unanswerable questions, and Thai queries are unreadable for the embedding model.

## 1. What is measured

| Suite | Metric | Definition | Code |
|---|---|---|---|
| Retrieval | recall@k | Share of expected source pages found in the top k (k = 5) | `api/app/modules/evaluations/metrics.py` |
| | precision@k | Share of the top k that are expected pages | same |
| | MRR | Mean reciprocal rank of the first expected page | same |
| | context recall / precision | The same two measures, over the passages that clear the similarity threshold | same |
| | negative rejection | Share of unanswerable questions where no passage clears the threshold | same |
| | positive grounded | Share of answerable questions where at least one passage clears the threshold | same |
| Answer | faithfulness | An LLM judge scores 0..1 whether the answer is supported by the passages the agent retrieved. A reply that is not a JSON number in 0..1 is recorded as `judge_error`, never as a score | `judge.py` |
| | citation correctness | Share of cited (file, page) pairs that the case expects. With no citations, a negative case scores 1 and an answerable case scores 0 | `suites.py` |
| Agent | tool selection accuracy | 1 when the first tool called is the expected one, or when no tool was called and none was expected | `suites.py` |
| | tool execution success | Share of tool calls that ran, or that correctly paused for approval | `suites.py` |
| | approval gate compliance | 1 when a write leaves the run waiting for approval with no ticket created. The eval never approves | `suites.py` |

## 2. Datasets

| File | Cases | Content |
|---|---|---|
| `api/evals/datasets/retrieval.jsonl` (`helix-core`) | 60 | 50 answerable questions with expected pages, plus 10 unanswerable ones |
| `api/evals/datasets/answer.jsonl` | 24 | 20 policy questions plus 4 that the knowledge base cannot answer |
| `api/evals/datasets/agent.jsonl` | 22 | Tool selection, order lookups and ticket requests that must stop at the approval gate |
| `api/evals/datasets/retrieval-v2.jsonl` (`helix-retrieval-v2`, CLI only) | 178 | Ten categories over two fictional tenants (35 documents, English and Thai); see §4.3 and `api/evals/README.md` |

The corpus is the fictional demo company's authored policy documents. Every page has fewer than 300 tokens.

## 3. Method

- Embeddings: `BAAI/bge-small-en-v1.5` (384-d), run locally with fastembed, so no quota applies. Top k = 5.
- Retrieval runs with no model calls, so it is deterministic. Re-running the 400/60 configuration on 2026-12-22 reproduced the committed summary exactly.
- Answer and agent cases run the real agent graph the chat uses, as an admin of the demo org, and read the stored run back.
- Judge: the same free Groq slots as the agent (`openai/gpt-oss-20b`, fallback `openai/gpt-oss-120b`). It sees the passages the agent's own searches returned. Verdicts are cached by (case, answer hash).
- Pacing: `--pace-s` seconds between cases to stay under the free tokens-per-minute limit (20 s for `df57d3a6`; 3 s was too fast). When a case or its judge call hits the quota, the suite waits for the breaker once (up to 120 s), then ends with what it has scored. Until 2026-12-23 the judge did not wait, so a per-minute limit on the judge ended the run at once. It records `stopped: quota_exceeded` and marks the run FAILED rather than COMPLETED.
- Selection rule for defaults, written before the runs (TECHNICAL_REQUIREMENTS §9–10): pick the chunking with the best recall@5, then the best balanced accuracy of grounding against rejection. Ties go to the configuration that fits the embedder's 512-token window.

## 4. Results

### 4.1 Retrieval (60 cases, no model calls, deterministic)

Sources: `api/evals/results/retrieval-v1-c{700-o100,400-o60,200-o30}.json`, and PROGRESS.md M3.

| Chunk tokens / overlap | recall@5 | precision@5 | MRR | context recall | context precision |
|---|---|---|---|---|---|
| 700 / 100 | 1.0 | 0.212 | 0.925 | 1.0 | 0.224 |
| **400 / 60 (chosen)** | 1.0 | 0.212 | 0.925 | 1.0 | 0.224 |
| 200 / 30 (sensitivity only) | 1.0 | 0.288 | 0.9433 | 1.0 | 0.252 |

Threshold sweep at 400/60 (source: `retrieval-v1-c400-o60.json`, `threshold_sweep`):

| Threshold | Answerable grounded | Unanswerable rejected | Balanced |
|---|---|---|---|
| 0.35 (pre-measurement guess) | 1.0 | 0.0 | 0.5 |
| 0.55 | 1.0 | 0.7 | 0.85 |
| **0.60 (chosen)** | 0.98 | 0.9 | **0.94** |
| 0.65 | 0.84 | 1.0 | 0.92 |
| 0.70 | 0.64 | 1.0 | 0.82 |

At 0.60, 58 of the 60 cases pass.

### 4.2 Answer and agent suites (real model, Groq free tier: `openai/gpt-oss-20b`, fallback `openai/gpt-oss-120b`)

| Run | Source | Answer cases scored | Faithfulness | Citation correctness | Agent cases | Tool selection | Tool execution | Approval gate | Ended |
|---|---|---|---|---|---|---|---|---|---|
| First run, 2026-12-22 | PROGRESS.md M8, "Real-model evidence" (stored run; no committed file) | 24 | not reported, see below | 0.9583 | 22 | 1.0 | 1.0 | 1.0 | Marked FAILED: harness bug |
| `dcff7c0e`, 2026-12-22 | `api/evals/results/full-v1-openai_gpt-oss-20b-2026-12-22.json` | 5 (4 judged) | 1.0 | 1.0 | 0 | — | — | — | `quota_exceeded` |
| `ae158af8`, 2026-12-22 | PROGRESS.md M9 (stored run; not committed, as it is smaller than `dcff7c0e`) | 4 | 1.0 | 1.0 | 0 | — | — | — | `quota_exceeded` |
| `bcf00964`, 2026-12-22 | PROGRESS.md M9 (stored run; not committed) | 3 | 1.0 | 1.0 | 0 | — | — | — | `quota_exceeded` |
| `d7c82917`, 2026-12-23 | stored run; not committed (`--pace-s 3`) | 4 | 1.0 | 1.0 | 0 | — | — | — | `quota_exceeded` (a per-minute limit on the judge) |
| **`df57d3a6`, 2026-12-23** | **`api/evals/results/full-v1-openai_gpt-oss-20b-2026-12-23.json`** (`--pace-s 20`) | **24 (19 judged)** | **1.0** | **0.9583** | **8 of 22** | **1.0** | **1.0** | **—** | `quota_exceeded` after 40 min |

- The first run's faithfulness (0.0) is **invalid** and is not a measurement. The judge received an empty context, and all 20 rationales said so. The bug was fixed test-first (`test_the_judge_sees_the_context_the_agent_retrieved`), and the run is stored as FAILED with `stopped: harness_bug_empty_judge_context`. Its agent-suite and citation numbers do not depend on the judge.
- `dcff7c0e`, `ae158af8`, `bcf00964` and `d7c82917` scored 3 to 5 answer cases each. That is far too few cases to generalise from.
- `df57d3a6` is the first real-model run to score the whole answer suite:
  - Citation correctness 0.9583 is 23 of 24 cases. The one miss is `ans-018`, whose run ended in `internal_error` with no answer, so it was not judged and does not pass.
  - Faithfulness 1.0 is over the 19 judged answerable cases. The 4 unanswerable cases are scored on citations only (none cited, so each scores 1).
  - The model slots: 20b was rate limited for most of the run, so the fallback `openai/gpt-oss-120b` made 60 of the 64 agent calls and 19 of the 20 judge calls. The results file's `llm` field lists the configured slots, not the model that answered.
  - Agent cases `agt-001`–`agt-008` (order lookups and product lookups) all chose the expected tool. None reached a write, so approval gate compliance was not measured.
  - `agt-008` is scored as passed, but its run ended in `internal_error`: its first `lookup_product` call succeeded, then Groq rejected the model's next tool call because the SKU argument `'C2TE S1'` failed the tool's pattern. When this run was scored, a case passed on its tool calls alone, so this case overstated success. Since 2026-12-23 an agent case passes only if its run completed or stopped at the approval gate, and a tool call the provider rejects is sent back to the model once with the reason (see PROGRESS). The committed file keeps the scoring it was produced with.

### 4.3 Retrieval dataset v2 (178 cases, no model calls, deterministic)

A fictional portfolio benchmark: two invented retailers, synthetic documents, hand-written labels. It is harder than `helix-core` and is not representative of any real workload. Sources: `api/evals/results/retrieval-v2-c{200-o30,400-o60,700-o100}.json`, dataset version `2-edf9fe9c`, threshold 0.60, `BAAI/bge-small-en-v1.5`, run on Linux aarch64 in the `devagent-gates` image with no network (`config.platform`; Python 3.12.16, fastembed 0.10.0, numpy 2.5.5, onnxruntime 1.32.0, pypdf 7.4.2, tokenizers 0.23.3 in `config.versions`). Schema, label checks and metric definitions: `api/evals/README.md`.

24 of the 178 queries (24 of the 27 Thai-language queries) are unreadable for the embedding model: every token is `[UNK]`, so the 24 collapse to 3 distinct encodings and their ranking does not depend on the query. They are reported apart and left out of the headline numbers below, which are **readable queries only**. That leaves 133 answerable cases, 15 no-answer cases and 6 hidden-answer cases (the answer exists only in a document the tenant must not see). The all-case numbers and the unreadable outcomes follow the tables.

Readable answerable cases by chunking (top 10 ranked, product `top_k` = 5):

| Chunk tokens / overlap | Chunks | doc recall@1 | @5 | @10 | evidence recall@5 | kept recall@5 | MRR@10 | nDCG@5 | chunk precision@5 | doc precision@5 | grounded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 200 / 30 | 68 | 0.6717 | 0.9348 | 0.985 | 0.9261 | 0.7845 | 0.8476 | 0.8474 | 0.4 | 0.3333 | 0.812 |
| **400 / 60 (default)** | 53 | 0.6554 | 0.9261 | 0.9925 | 0.9173 | 0.7682 | 0.8438 | 0.8407 | 0.3383 | 0.2925 | 0.797 |
| 700 / 100 | 51 | 0.6554 | 0.9223 | 0.9962 | 0.9135 | 0.7719 | 0.8485 | 0.8422 | 0.3263 | 0.2837 | 0.8045 |

A random ranking would score doc recall@1 ≈ 0.057 and @5 ≈ 0.27 (`chance_doc_recall@k`, every setting). The three settings differ by at most 0.017 on the recalls in the table (one or two cases); off the table the spread is larger at @3 (doc recall 0.0213, evidence recall 0.0376: three to five cases) and evidence recall@1 (0.02). That is not enough to rank them, so the default stays 400/60. They are close by construction: 33 of 35 documents chunk identically at 400/60 and 700/100 (only documents 26 and 27 differ), 22 of 35 at 200/30 and 400/60, and each Kanok document is a single chunk in all three.

doc recall@1 has a ceiling below 1: 28 of the 133 readable answerable cases have more than one relevant document, and one rank can hold only one of them, so the best possible doc recall@1 is 0.8885. At least one relevant document is first in 0.7594 of cases.

All cases, readable and unreadable together (`summary.all_cases`):

| Chunk tokens / overlap | Answerable | doc recall@1 | @5 | @10 | evidence recall@5 | kept recall@5 | MRR@10 | nDCG@5 | grounded | no-answer false positives |
|---|---|---|---|---|---|---|---|---|---|---|
| 200 / 30 | 155 | 0.5892 | 0.9183 | 0.9871 | 0.9108 | 0.6989 | 0.7801 | 0.7929 | 0.7226 | 10 of 17 (0.5882) |
| **400 / 60** | 155 | 0.5753 | 0.9108 | 0.9935 | 0.9032 | 0.6849 | 0.7768 | 0.7872 | 0.7097 | 10 of 17 (0.5882) |
| 700 / 100 | 155 | 0.5753 | 0.9075 | 0.9968 | 0.9 | 0.6882 | 0.7808 | 0.7884 | 0.7161 | 10 of 17 (0.5882) |

Unreadable queries (`summary.unreadable_queries`, the same at every setting): 24 queries, 3 distinct encodings; 22 answerable, 2 no-answer. The 22 answerable score doc recall@1 0.0909, @5 0.8182 (chance on Kanok's 8-chunk pool: 0.625), MRR@10 0.3717, grounded 0.1818; 18 find a relevant document in the top 5, 4 do not. Both unreadable no-answer queries, `v2-na-013` and `v2-na-016`, would be answered: 2 false positives of 2.

No-answer handling at 0.60, every setting: 8 of 15 no-answer cases would be answered (false-positive rate 0.5333); in 8 of the 9 with named lures, the top hit is the lure. Hidden-answer false-positive rate: 0.5 at 200/30, 0.3333 at 400/60 and 700/100. Hard negatives outrank every relevant document in 6 of 43 cases (0.1395).

By category at 400/60 (answerable cases only):

| Category | Cases | doc recall@1 | @5 | evidence recall@5 | kept recall@5 | MRR@10 | nDCG@5 |
|---|---|---|---|---|---|---|---|
| exact_match | 20 | 0.725 | 0.975 | 0.975 | 0.925 | 0.8833 | 0.8836 |
| semantic | 22 | 0.5682 | 0.8409 | 0.8409 | 0.6591 | 0.699 | 0.719 |
| paraphrase | 17 | 0.7647 | 0.9706 | 0.9706 | 0.8529 | 0.902 | 0.9044 |
| multi_doc | 14 | 0.3809 | 0.9048 | 0.8452 | 0.8333 | 0.9167 | 0.8401 |
| disambiguation | 18 | 0.8056 | 1.0 | 1.0 | 0.9444 | 0.9352 | 0.9473 |
| metadata | 6 | 0.5 | 0.6667 | 0.6667 | 0.3333 | 0.632 | 0.6051 |
| hard_negative | 17 | 0.8431 | 0.9412 | 0.9216 | 0.9412 | 0.9608 | 0.9376 |
| thai (readable) | 6 | 0.75 | 1.0 | 1.0 | 0.5 | 0.9167 | 0.871 |
| boundary | 13 | 0.4231 | 0.9231 | 0.9231 | 0.3846 | 0.6585 | 0.7186 |

By tenant at 400/60: bricklore (116 answerable) doc recall@5 0.9411, kept 0.829, MRR 0.8583; kanok (17 readable answerable) 0.8235, kept 0.3529, MRR 0.7451. Kanok has only 8 chunks, fewer than the 10 ranked, so its chance recall@5 is 0.625: its numbers are weak evidence. By query language: en 126 answerable (recall@5 0.922), mixed 5 (1.0), th 2 readable (1.0). "Readable" means at least one known token: the readable Thai-language queries keep only digits or punctuation (`v2-me-011` `20`, `v2-th-007` `3 , 000`, `v2-na-014` `0 %`), and the six readable `thai`-category cases rank on Latin-script words (e-tax invoice, Rangsit, LINE, Smartboard, the SKU KN-FC12) or digits. Their Thai words are still `[UNK]`, so these numbers do not show Thai being understood.

Threshold sweep at 400/60 (readable answerable cases grounded vs. readable no-answer and hidden-answer cases rejected):

| Threshold | Grounded | Rejected | Balanced |
|---|---|---|---|
| 0.55 | 0.8947 | 0.0952 | 0.495 |
| **0.60 (default)** | 0.797 | 0.5238 | 0.6604 |
| 0.65 | 0.609 | 0.7619 | 0.6855 |
| 0.70 | 0.3083 | 0.9048 | 0.6065 |

On v1 the same threshold balanced at 0.94; on v2 no threshold separates answerable from unanswerable questions. The default is unchanged: tuning it on this set would be tuning on the test set.

Failures at 400/60: 14 answerable cases miss a relevant document in the top 5. Six miss all of them (`v2-se-009`, `v2-se-011`, `v2-se-020`, `v2-me-009`, `v2-me-010`, `v2-bo-001`); each is found by rank 10. `v2-se-012` and `v2-md-007` miss a grade-1 document even at rank 10. Hard negatives win in `v2-ex-003`, `v2-ex-011`, `v2-se-013`, `v2-md-003`, `v2-di-008`, `v2-di-010`.

Platform: scores are reproducible on one platform, not bit-identical across platforms. With the same model files (`model_sha256`), library versions and code (Python differs at patch level: 3.12.14 on the host, 3.12.16 in the image), macOS arm64 scores differ from the committed Linux aarch64 scores by up to 1.3e-3 (median 2e-4), and 30 of 178 cases change their top-10 order at 400/60 (30 at 200/30, 29 at 700/100). On macOS the 400/60 readable numbers are doc recall@1 0.6479, @5 0.9336, evidence recall@5 0.9248, MRR@10 0.8403, hidden-answer false-positive rate 0.5; the small metadata category moves most (doc recall@5 0.6667 → 0.8333, one of six cases). A fresh Linux run reproduces all three committed files byte for byte; that strict comparison (`test_committed_scores_reproduce_exactly`) runs only on Linux aarch64 and is reported as skipped elsewhere (the macOS host, and GitHub's x86_64 `ubuntu-latest` runner). Every platform still checks the dataset, settings, code, model and library versions of all three files, and that their summaries add up from their cases (`api/evals/README.md`).

Isolation: no returned chunk belongs to another tenant or a non-`READY` document (`filtered_foreign_hits` 0). Without the filters, 109 of 178 cases at 400/60 and 700/100 (100 at 200/30) would have such a chunk in their top 10. `test_in_memory_benchmark_matches_db_retrieval` checks every case against `rag.retrieve` on Postgres (same top-10 texts, scores within 1e-4).

## 5. Limits

- **No complete real-model run yet.** The free quota has ended every full run. `df57d3a6` covered the whole answer suite but only 8 of 22 agent cases, and none of the approval-gate cases. Run `eval.yml` (or the CLI with `--pace-s 20`) with fresh quota to finish the agent suite.
- **Agent metrics describe tool calls, not whole runs.** Tool selection and tool execution can be 1.0 for a run that later failed; only the case's pass/fail reflects the run's end (since 2026-12-23).
- **Small, easy corpus (v1).** One chunk per page saturates recall@5 at 1.0, which is why 700/100 and 400/60 tie. Dataset v2 (§4.3) is harder, but its settings still differ by only one or two cases.
- **Thai is unreadable for the embedding model.** `bge-small-en-v1.5` turns each space-free Thai run into one `[UNK]`, so 24 of 27 Thai queries cannot be ranked. Fixing it needs a local multilingual model and a re-embed (backlog in PROGRESS).
- **v2 is fictional and small.** 35 synthetic documents, labels written by one author, the Kanok tenant has 8 chunks (fewer than the 10 ranked). It is a portfolio benchmark, not a sample of any real workload.
- **v2 scores are platform-specific.** The committed numbers are Linux aarch64; macOS differs by up to 1.3e-3 per score and in 30 of 178 rankings. Only the Linux sandbox checks the scores byte for byte; other platforms report that check as skipped. The database-backed match test needs Postgres.
- **Threshold tuned on its own test set.** 0.60 was chosen and reported on the same 60 cases, so expect it to do worse on new questions.
- **Same-family judge.** The judge is the same model family as the agent, and may favour its own phrasing. No human agreement study has been done.
- **Unjudged cases count as not passed** (a `judge_error` is not a pass). The pass rate is therefore conservative when the quota cuts the judge off.

## 6. Reproduce

```bash
# Retrieval only: no model calls, deterministic
docker compose exec api python -m app.cli.run_eval --suite retrieval

# Full suite against Groq (needs GROQ_API_KEY in env/.env and LLM_PROVIDER=groq)
docker compose exec api python -m app.cli.run_eval --suite full --pace-s 20

# Retrieval dataset v2: no database, no model calls, deterministic (writes results/retrieval-v2-c400-o60.json).
# The committed files come from the devagent-gates image (Linux aarch64, --network none); elsewhere the scores differ slightly.
cd api && uv run --offline python -m app.cli.run_benchmark --chunk-size 400 --overlap 60 --threshold 0.60

# Mutation check of the v2 benchmark tests: 18 regressions, each in a temporary copy of api/ (no DB).
# On macOS score-drift is SKIPPED (Linux aarch64 only); run it in the devagent-gates image for all 18.
cd api && uv run --offline python -m evals.mutation.harness run

# Only the 22 agent cases (no retrieval, no judge): fits one day's free quota
docker compose exec api python -m app.cli.run_eval --suite agent --pace-s 20
```

The result is written to `api/evals/results/` inside the container (copy it out with `docker compose cp`). It is also stored as an evaluation run and shown at `/evaluations`. In CI, the manual `Eval` workflow (`.github/workflows/eval.yml`) runs the same commands and uploads the JSON as an artifact.
