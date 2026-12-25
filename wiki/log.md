# Wiki log

Append-only. One entry per change, newest last: `## [YYYY-MM-DD] <ingest|query|lint> | <subject>`, then a line on what changed and its sources.

## [2026-12-23] ingest | wiki created
Seeded from M0–M9 and the 2026-12-23 work: `docs/PROGRESS.md`, `docs/EVAL_REPORT.md`, `docs/ADR.md`, the code under `api/app` and `src/`, and runs `dcff7c0e`, `df57d3a6`, `699c4b68`. Pages: codebase-map, llm-providers, evaluations, dev-loop, ui-patterns.

## [2026-12-23] ingest | devagent A0
Added `devagent.md` from `docs/agent/ARCHITECTURE.md` (§13), `docs/agent/A0_PLAN.md`, the code under `devagent/src/devagent/`, and the devagent A0 entry in `docs/PROGRESS.md`. Listed it in `index.md`.

## [2026-12-23] ingest | devagent A1 and two independent reviews
Updated `devagent.md` (status, commands with `PYTHONPATH=src`, discovery, review lessons) from `docs/agent/A1_PLAN.md`, `docs/agent/ARCHITECTURE.md` §14, the code under `devagent/src/devagent/` and the devagent A1 entry in `docs/PROGRESS.md`.


## [2026-12-24] ingest | devagent container sandbox and its review
Updated `devagent.md` (status, commands, `sandbox.py`, sandbox lessons) from `docs/agent/ARCHITECTURE.md` §15, the commits `b7f10ee`, `48b1d84`, `32434f2` on `agent-a2`, and runs `c421f794` and `c238df95` in `.devagent/state.db`. Added the second-review lessons (R1 case alias, R2, R3) from commit `b8aafc4`.

## [2026-12-24] ingest | devagent sandbox third verification
Updated `devagent.md` (V1 symlinked HEAD and commondir, V3 inherited git variables) from commit `6ec8ed3`, `docs/agent/ARCHITECTURE.md` §15 and run `cc13136a`.

## [2026-12-24] ingest | devagent Claude runtime (A2)
Updated `devagent.md` (status, runtime lessons) from `docs/agent/A2_PLAN.md`, commits `572ea4b`..`dc92f67`, and runs `48440db5`, `4ad10421` in `.devagent/state.db`.

## [2026-12-24] ingest | devagent loop and prune (A3)
Updated `devagent.md` (status, commands, loop lessons) from `docs/agent/A3_PLAN.md`, commits `6f868a9` and `121a6dc`, and runs `3f1ee2d8`, `53b3da87`, `819d8851` in `.devagent/state.db`.

## [2026-12-24] ingest | e2e isolation
Updated `dev-loop.md` (E2E row, the trap that sent e2e SQL to the default stack) from `tests/e2e/isolation.ts`, `docker/compose.e2e.yml` and the 2026-12-24 PROGRESS entry.

## [2026-12-24] ingest | merge e288098 and task-branch archive
No page change needed beyond `dev-loop.md`; the merge and archive are recorded in the 2026-12-24 PROGRESS entry (merge `e288098`, archive in `.devagent/archive/` and `../Customer_support.archive/`).

## [2026-12-24] ingest | gate hardening N1, N2, N4
Updated `devagent.md` (new section on the discovery audit; SKIPPED gates; discovery_ref) from commits `3ef6058` and `1fa9bf3`, and `dev-loop.md` (API and Stack rows, `TEST_PG` guard) from `api/tests/conftest.py` and the 2026-12-24 PROGRESS entry.

## [2026-12-24] ingest | sandbox web-build and e2e gate (N8a)
Updated `devagent.md` (offline fonts, the Turbopack HTTP fetch, the e2e gate and its proofs) from commit `e0db1c3`, `scripts/e2e_sandbox.sh`, `tests/e2e/isolation.ts` and the 2026-12-24 PROGRESS entry.

## [2026-12-24] ingest | review fixes R-M1 to R-M5
Updated `devagent.md` (image tag vs build files, RED exit code, `api+web` class; the stale offline-fonts lesson) from `devagent/config.toml`, `devagent/sandbox/Dockerfile`, `verify.met`, `policy.diff_class` and the 2026-12-24 execution-window PROGRESS entry.

## [2026-12-24] ingest | TXT decoding (brief §9 M2)
No page covers ingestion decoding; the fix is recorded in commit `d6fae80`, `api/app/modules/ingestion/extract.py` and the 2026-12-24 execution-window PROGRESS entry.

## [2026-12-24] ingest | product-api: no-store, eval suite errors, roadmap
No wiki page covers these; recorded in commits `d92c2b6`, `7222830` and the eval-suite fix on branch `product-api`, `docs/PRODUCT_ROADMAP.md` and the 2026-12-24 product PROGRESS entry.

## [2026-12-24] ingest | failed runs store a reply (brief §9 M4)
Updated `llm-providers.md` (a run ending in `internal_error` or `run_timeout` stores an assistant message; `interrupted` does not) from `api/app/modules/agent/service.py` (`_fail`) and the 2026-12-24 execution-window PROGRESS entry.

## [2026-12-24] ingest | agent task Agent run that times out or errors stores an assistant message in its conversation (devagent task 6e963e26)
Recorded by devagent run b961e02c on `agent/6e963e26-c816-40fd-afa9-cee565d7d8e4-agent-run-that-times-out-or-errors-store`; evidence in `docs/PROGRESS.md`.

## [2026-12-24] ingest | M-17 review follow-up
Added `test_failure_after_the_answer_is_stored_keeps_one_reply` (`api/tests/test_agent_failure_message.py`) for the duplicate guard in `_fail`; rulings on the other two LOW findings are in the M-17 PROGRESS entry. No page change: `llm-providers.md` already states the behaviour.

## [2026-12-24] ingest | tool names as pseudo-citations (brief §9 M4)
No page covers RAG citations; the fix is recorded in `api/app/modules/rag/citations.py` (`_tool_marker`, built lazily from the tool registry) and the 2026-12-24 execution-window PROGRESS entry.

## [2026-12-24] ingest | agent task Tool names in an answer are not left in the text as pseudo-citations (devagent task 3360804a)
Recorded by devagent run 9195086f on `agent/3360804a-e027-4edd-b4fa-7f9022b932f5-tool-names-in-an-answer-are-not-left-in`; evidence in `docs/PROGRESS.md`.

## [2026-12-24] ingest | product branches merged
`product-api`, M-17 and M-21 merged into `m9-deploy-readiness` (`e3fc2c1`, `2095b4f`, `63cc45d`); evidence in the 2026-12-24 merge entry of `docs/PROGRESS.md`. Lesson: a scratch worktree's `.git` file points into the main checkout, which the sandbox does not mount, so the sandbox `whitespace` gate exits 128 there; run `git diff --check` on the host instead.

## [2026-12-24] ingest | history token budget (M-19)
Updated `codebase-map.md` (step 2: `_history` keeps the newest turns within `AGENT_HISTORY_TOKENS`) from `api/app/modules/conversations/service.py` and the M-19 PROGRESS entry.

## [2026-12-24] ingest | judge cache key (M-29)
Updated `evaluations.md` (verdicts cached by `judge_key`: version, case, judge provider and model, max_tokens, endpoint, exact judge messages; old rows kept, never reused) from `api/app/modules/evaluations/{judge,suites,service}.py` and the M-29 PROGRESS entry.

## [2026-12-24] ingest | M-19 and M-29 merged
`product-history-budget` and `product-judge-cache` merged into `m9-deploy-readiness` (`49402cf`, `849af0f`); `codebase-map.md` and `evaluations.md` already describe the merged code. Evidence in the PROGRESS entry of the same name.

## [2026-12-24] ingest | retrieval dataset v2
Updated `evaluations.md` (v2 suite and command; traps: version covers the corpus, committed c400 file is pinned by a test, unreadable Thai queries, NFKC evidence, top-5 vs top-10 metrics, small Kanok pool, platform-specific scores) from `api/app/modules/evaluations/benchmark.py`, `api/evals/README.md` and the PROGRESS entry "Retrieval dataset v2".

## [2026-12-25] ingest | retrieval v2 review fixes
Updated `evaluations.md` (v2 traps: all three result files checked on every platform, `CODE_FILES` import check, unreadable and all-case blocks, measured platform drift, strict test skipped off Linux aarch64) from `api/app/modules/evaluations/benchmark.py`, `api/tests/test_retrieval_benchmark.py`, `api/evals/README.md` and the PROGRESS entry "Retrieval v2 review fixes".

## [2026-12-25] ingest | retrieval v2 mutation harness
Updated `evaluations.md` (v2 traps: the `api/evals/mutation/` harness, isolated copies, CAUGHT needs an assertion matching `expect`, `score-drift` SKIPPED off Linux aarch64, whole-value asserts) from `api/evals/mutation/{harness,mutations}.py`, `api/tests/test_mutation_harness.py` and the PROGRESS entry "Retrieval v2 mutation harness".

## [2026-12-25] ingest | retrieval v2 integration review
Updated `evaluations.md` (drift is 29–30 of 178 rankings; a Linux-only mutation must be invisible to every platform-free test, so `score-drift` moved from rank 1 to rank 10) from `api/evals/mutation/mutations.py`, `api/tests/test_mutation_harness.py` and the PROGRESS entry "Retrieval v2 integration review"; report in `docs/reviews/retrieval-v2-integration-2026-12-25.md`.
