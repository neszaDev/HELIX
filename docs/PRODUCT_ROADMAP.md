# HELIX product roadmap

Product outcomes, not milestones. Each row says what is measured today, where the number comes from, and the next task that moves it. A number appears here only if a run produced it. Update this file whenever a task changes a row. Requirement status still lives in the Definition of Done in `docs/PROGRESS.md`.

Last updated: 2026-12-24, on `m9-deploy-readiness` after merging M-19 (`product-history-budget`) and M-29 (`product-judge-cache`).

## Outcomes

| # | Area | Measured today | Source | Gap | Next task |
|---|---|---|---|---|---|
| 1 | RAG retrieval relevance | recall@5 = 1.0 on 60 cases, every chunking setting | `docs/EVAL_REPORT.md` §4.1 | The dataset is too easy: the settings cannot be compared. | Retrieval dataset v2 with longer, harder documents. It needs no model calls, so it costs $0 to run. |
| 2 | Agent tool correctness | Tool selection 1.0 and tool execution 1.0 on the agent cases scored in `df57d3a6` | `docs/EVAL_REPORT.md` §4.2 | The approval gate was never reached with a real model. `agt-008` ended in `internal_error`. | Agent cases that reach a write. The real-model run needs approval (Groq quota). |
| 3 | Ingestion reliability | API ingestion tests pass (291–292) | `docs/PROGRESS.md` 2026-12-24 entries | Paragraph breaks become spaces (changes the embeddings, so retrieval must be re-measured). A chunked upload over 10 MB through :3000 gets 422, not 413. | Paragraph breaks, measured on the retrieval suite before and after. |
| 4 | Citation accuracy and grounding | Citation correctness 0.9583 (23 of 24); faithfulness 1.0 over 19 judged answers | `docs/EVAL_REPORT.md` §4.2 | Markdown split by a citation code stays raw. Tool names alone in brackets are now removed from stored answers (M-21, merged `63cc45d`); the live stream still shows them. | — |
| 5 | Workflow completion (UX) | Playwright e2e: 33 passed | `docs/PROGRESS.md` N8a entry | A refused first send leaves an empty conversation. Focus is lost when the composer is disabled. A run that times out or errors now stores a reply (M-17, merged `2095b4f`). | — |
| 6 | Performance and reliability | No latency or load measurement exists | — | History now fits a 1500-token budget (branch `product-history-budget`), so a long chat answers after a search; a turn with two tool calls or a digit-heavy 4000-char question can still stop with `token_budget`. A missing `GROQ_API_KEY` fails on the first chat, not at startup. Readiness returns 503 on an unmigrated database. | M-22, then M-29 (judge cache key). |
| 7 | Security and tenant isolation | Foreign-org 404 tests in the API suite. Authenticated JSON is `no-store` (merged `e3fc2c1`). | `api/tests`, `docs/PROGRESS.md` | No RateLimit headers, no Origin check, no rate limit on register, replay or the password check. Session and CSRF are not rotated after a password change. | Each of these changes the security model, so each needs the author's approval. |
| 8 | Evaluation coverage | Retrieval 60, answer 24, agent 22 cases | `api/evals/datasets/*.jsonl` | A failed eval returns 201. A stored verdict is now reused only when every judge input is identical (M-29, branch `product-judge-cache`). A suite exception dropped scored rows (fixed, merged `e3fc2c1`). | Retrieval dataset v2. M-13 changes the API contract, so it needs approval. |

## Blocked on the author

- Real-model evaluation (Groq quota).
- The security-model items in row 7.
- M-13: changing the status code a failed eval returns is an API contract change.
