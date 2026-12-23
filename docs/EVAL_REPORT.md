# HELIX AI: Evaluation Report

This report covers what HELIX AI measures and how. It gives the numbers measured so far, and says what has **not** been measured. Every figure names its source: a committed results file under `api/evals/results/` or an evidence entry in [PROGRESS.md](PROGRESS.md). Nothing here is estimated.

**Status (2026-12-23).** Retrieval is measured in full and is reproducible. The answer suite has now run in full against a real free model (`df57d3a6`: all 24 cases, committed). The agent suite has not: that run stopped on the free quota after 8 of 22 agent cases, and the only full agent-suite numbers come from one stored run with no committed results file. Read the results with that in mind.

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

## 5. Limits

- **No complete real-model run yet.** The free quota has ended every full run. `df57d3a6` covered the whole answer suite but only 8 of 22 agent cases, and none of the approval-gate cases. Run `eval.yml` (or the CLI with `--pace-s 20`) with fresh quota to finish the agent suite.
- **Agent metrics describe tool calls, not whole runs.** Tool selection and tool execution can be 1.0 for a run that later failed; only the case's pass/fail reflects the run's end (since 2026-12-23).
- **Small, easy corpus.** One chunk per page saturates recall@5 at 1.0, which is why 700/100 and 400/60 tie. Dataset v2 needs longer, harder documents before chunking can be compared meaningfully.
- **Threshold tuned on its own test set.** 0.60 was chosen and reported on the same 60 cases, so expect it to do worse on new questions.
- **Same-family judge.** The judge is the same model family as the agent, and may favour its own phrasing. No human agreement study has been done.
- **Unjudged cases count as not passed** (a `judge_error` is not a pass). The pass rate is therefore conservative when the quota cuts the judge off.

## 6. Reproduce

```bash
# Retrieval only: no model calls, deterministic
docker compose exec api python -m app.cli.run_eval --suite retrieval

# Full suite against Groq (needs GROQ_API_KEY in env/.env and LLM_PROVIDER=groq)
docker compose exec api python -m app.cli.run_eval --suite full --pace-s 20

# Only the 22 agent cases (no retrieval, no judge): fits one day's free quota
docker compose exec api python -m app.cli.run_eval --suite agent --pace-s 20
```

The result is written to `api/evals/results/` inside the container (copy it out with `docker compose cp`). It is also stored as an evaluation run and shown at `/evaluations`. In CI, the manual `Eval` workflow (`.github/workflows/eval.yml`) runs the same commands and uploads the JSON as an artifact.
