# HELIX product roadmap

Product outcomes, not milestones. Each row says what is measured today, where the number comes from, and the next task that moves it. A number appears here only if a run produced it. Update this file whenever a task changes a row. Requirement status still lives in the Definition of Done in `docs/PROGRESS.md`.

Last updated: 2026-12-24, at `b166dbd` plus branch `product-api`.

## Outcomes

| # | Area | Measured today | Source | Gap | Next task |
|---|---|---|---|---|---|
| 1 | RAG retrieval relevance | recall@5 = 1.0 on 60 cases, every chunking setting | `docs/EVAL_REPORT.md` §4.1 | The dataset is too easy: the settings cannot be compared. | Retrieval dataset v2 with longer, harder documents. It needs no model calls, so it costs $0 to run. |
| 2 | Agent tool correctness | Tool selection 1.0 and tool execution 1.0 on the agent cases scored in `df57d3a6` | `docs/EVAL_REPORT.md` §4.2 | The approval gate was never reached with a real model. `agt-008` ended in `internal_error`. | Agent cases that reach a write. The real-model run needs approval (Groq quota). |
| 3 | Ingestion reliability | API ingestion tests pass (291–292) | `docs/PROGRESS.md` 2026-12-24 entries | Paragraph breaks become spaces (changes the embeddings, so retrieval must be re-measured). A chunked upload over 10 MB through :3000 gets 422, not 413. | Paragraph breaks, measured on the retrieval suite before and after. |
| 4 | Citation accuracy and grounding | Citation correctness 0.9583 (23 of 24); faithfulness 1.0 over 19 judged answers | `docs/EVAL_REPORT.md` §4.2 | Tool names can appear in the answer as pseudo-citations. Markdown split by a citation code stays raw. | M-21, queued as devagent Phase 5 task 2. |
| 5 | Workflow completion (UX) | Playwright e2e: 33 passed | `docs/PROGRESS.md` N8a entry | A run that times out or errors leaves no reply in the conversation. A refused first send leaves an empty conversation. Focus is lost when the composer is disabled. | M-17, queued as Phase 5 task 1. It is waiting for plan approval. |
| 6 | Performance and reliability | No latency or load measurement exists | — | 10 history messages can exceed the token budget. A missing `GROQ_API_KEY` fails on the first chat, not at startup. Readiness returns 503 on an unmigrated database. | M-19 (history budget), then M-22. |
| 7 | Security and tenant isolation | Foreign-org 404 tests in the API suite. Authenticated JSON is `no-store` (branch `product-api`). | `api/tests`, `docs/PROGRESS.md` | No RateLimit headers, no Origin check, no rate limit on register, replay or the password check. Session and CSRF are not rotated after a password change. | Each of these changes the security model, so each needs the author's approval. |
| 8 | Evaluation coverage | Retrieval 60, answer 24, agent 22 cases | `api/evals/datasets/*.jsonl` | A failed eval returns 201. The judge cache key lacks the context hash and the judge model. A suite exception dropped scored rows (fixed on `product-api`). | M-29 (judge cache key, API-only). M-13 changes the API contract, so it needs approval. |

## Blocked on the author

- Real-model evaluation (Groq quota).
- The security-model items in row 7.
- M-13: changing the status code a failed eval returns is an API contract change.
- The devagent plan approval for M-17 (run `b961e02c`).
