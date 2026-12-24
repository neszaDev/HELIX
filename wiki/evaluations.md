# Evaluations

Sources: `api/app/modules/evaluations/{suites,service,judge,metrics,benchmark}.py`, `api/app/cli/{run_eval,run_benchmark}.py`, `api/evals/README.md`, `docs/EVAL_REPORT.md` (the report of record), `docs/PROGRESS.md`. Numbers on this page are copied from committed results or stored runs; never add an estimate.

## Suites and commands

| Suite | Cases | Model calls | Command (inside the api container) |
|---|---|---|---|
| retrieval (`helix-core`) | 60 | none, deterministic | `python -m app.cli.run_eval --suite retrieval` |
| full (`helix-full`) | 60 retrieval + 24 answer + 22 agent | agent + judge | `python -m app.cli.run_eval --suite full --pace-s 20` |
| agent (`helix-agent`) | 22 agent | agent only | `python -m app.cli.run_eval --suite agent --pace-s 20` |
| retrieval v2 (`helix-retrieval-v2`) | 178 over 35 fictional docs, 2 tenants | none, deterministic | `cd api && uv run --offline python -m app.cli.run_benchmark` (host, no DB); CLI only, not an `EvalCreate.dataset` value |

Results land in `/app/evals/results/` inside the container; copy out with `docker compose cp api:/app/evals/results/<file> api/evals/results/`. The manual GitHub workflow `eval.yml` runs the same commands.

## Scoring rules that are easy to get wrong

- An unjudged answer (`judge_error`) never counts as a pass; a run that stopped (`run_failed`) is never judged.
- An agent case passes only when its run ended `COMPLETED` or `AWAITING_APPROVAL` (since `e5cdb45`). Tool selection and tool execution still describe the tool calls alone, so they can be 1.0 for a run that later failed.
- Write cases must stop at the approval gate with no ticket; the harness cancels them after scoring and never approves.
- Judge verdicts are cached by `judge_key` (M-29): sha256 of canonical JSON of `JUDGE_VERSION`, case id, judge provider and model, `max_tokens`, the Ollama endpoint, and the exact judge messages (rubric + question + context + answer). The lookup uses the first configured judge model; a verdict is stored under the model that served it, so a fallback's verdict is not reused for the primary. Only rows with a parsed score and a `judge_key` are reused; rows from before M-29 are kept but never reused. Bump `JUDGE_VERSION` when `parse_verdict`, the score scale or the judge's model parameters change (`tests/test_judge_cache.py` pins the parameters). The context in the key is re-retrieved after the agent run (`suites._contexts`), so it is what the judge saw, which can differ from what the agent saw if documents changed during the run.
- On quota, a case or its judge call waits for the breaker once (at most 120 s), then the suite ends with what it scored: status `FAILED`, `summary.stopped = "quota_exceeded"`. A partial run is evidence of the cases it scored, nothing more.

## Retrieval v2 traps

- The v2 version hashes the dataset, manifest and every corpus file; editing a corpus document changes it. `test_benchmark_is_reproducible_and_isolated` compares a fresh run with the committed `retrieval-v2-c400-o60.json`, so regenerate that file after any change to the dataset, corpus or scoring code.
- Thai queries mostly encode as `[UNK]` with `bge-small-en-v1.5`; such rows are `unreadable_queries` and excluded from every other family. Do not read Thai quality off the positives (PROGRESS 2026-12-24, retrieval dataset v2).
- Evidence matching applies NFKC to the evidence (documents are NFKC'd at ingestion; Thai SARA AM splits). Product queries are not normalised.
- `grounded`, `relevant_best_score` and `kept_doc_recall@5` look at the top 5; recall, MRR and nDCG rank to 10.
- The Kanok tenant has 8 chunks, fewer than the depth: compare its numbers with `chance_doc_recall@k`.
- Scores are platform-specific: the quantized bge model gives slightly different vectors on macOS arm64 and Linux aarch64, which flips near ties (one case per metric at 400/60). The committed v2 results come from the `devagent-gates` image; regenerate them there, not on the host. `model_sha256` hashes only `snapshots/` files, so it matches across machines with the same weights.

## Slots and stuck runs

- One eval runs per org at a time; a second start gets 409.
- A `RUNNING` row is reaped as `FAILED` after 10 minutes (retrieval) or 2 hours (`helix-full`, `helix-agent`). If you kill a run, set its row `FAILED` with `completed_at = now()` (the same update the reaper makes) instead of waiting.

## Real-model run history (Groq free tier)

| Run | Date | Pace | Answer | Agent | Ended | Kept as |
|---|---|---|---|---|---|---|
| first run | 2026-12-22 | | 24 | 22 | harness bug: judge got empty context; faithfulness invalid | stored run, see EVAL_REPORT |
| `dcff7c0e` | 2026-12-22 | | 5 | 0 | `quota_exceeded` | committed file |
| `ae158af8`, `bcf00964` | 2026-12-22 | | 4, 3 | 0 | `quota_exceeded` | stored runs |
| `d7c82917` | 2026-12-23 | 3 s | 4 | 0 | judge hit the per-minute limit and did not wait (fixed in `0984221`) | stored run |
| `df57d3a6` | 2026-12-23 | 20 s | 24 | 8 | `quota_exceeded` after 40 min | committed: `full-v1-openai_gpt-oss-20b-2026-12-23.json` |
| `699c4b68` | 2026-12-23 | 20 s | — | 5 | `quota_exceeded` after 2 min (budget spent earlier that day) | not committed |

Still unmeasured on a real model: the 14 agent cases after `agt-008`, including every approval-gate case. Run `--suite agent --pace-s 20` on a day with untouched quota, and run nothing else against Groq that day first.

## When you add a result

Commit a results file only if it adds evidence beyond what is committed. Update `docs/EVAL_REPORT.md` (table, notes, limits), the PROGRESS entry, and the run history above, with the run id on every number.
