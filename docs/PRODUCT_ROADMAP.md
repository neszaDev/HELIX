# HELIX product roadmap

Product outcomes, not milestones. Each row says what is measured today, where the number comes from, and the next task that moves it. A number appears here only if a run produced it. Update this file whenever a task changes a row. Requirement status still lives in the Definition of Done in `docs/PROGRESS.md`.

Last updated: 2026-12-25, on branch `product-retrieval-dataset-v2` (retrieval dataset v2 and its review fixes; not merged).

## Outcomes

| # | Area | Measured today | Source | Gap | Next task |
|---|---|---|---|---|---|
| 1 | RAG retrieval relevance | v2 (178 cases, 400/60, Linux), readable queries only (133 answerable): doc recall@1 0.6554, @5 0.9261, @10 0.9925; MRR@10 0.8438; nDCG@5 0.8407; no-answer false-positive rate 0.5333 (8 of 15). All 178 cases (155 answerable): doc recall@1 0.5753, @5 0.9108, MRR@10 0.7768, no-answer false-positive rate 0.5882 (10 of 17). The 24 unreadable Thai queries are left out of the first set. v1: recall@5 = 1.0 on 60 cases | `docs/EVAL_REPORT.md` §4.1, §4.3; `api/evals/results/retrieval-v2-*.json` | No threshold separates answerable from unanswerable questions (best balanced 0.6855 at 0.65). Thai queries encode as `[UNK]`. The chunker drops text in space-free runs over 100 characters and sentence-final Thai marks. | A local multilingual embedding model ($0), measured on v2 before and after; needs a model and dimension decision and a re-embed. Then the chunker data-loss fixes. |
| 2 | Agent tool correctness | Tool selection 1.0 and tool execution 1.0 on the agent cases scored in `df57d3a6` | `docs/EVAL_REPORT.md` §4.2 | The approval gate was never reached with a real model. `agt-008` ended in `internal_error`. | Agent cases that reach a write. The real-model run needs approval (Groq quota). |
| 3 | Ingestion reliability | API ingestion tests pass (291–292) | `docs/PROGRESS.md` 2026-12-24 entries | Paragraph breaks become spaces (changes the embeddings, so retrieval must be re-measured). A chunked upload over 10 MB through :3000 gets 422, not 413. | Paragraph breaks, measured on the retrieval suite before and after. |
| 4 | Citation accuracy and grounding | Citation correctness 0.9583 (23 of 24); faithfulness 1.0 over 19 judged answers | `docs/EVAL_REPORT.md` §4.2 | Markdown split by a citation code stays raw. Tool names alone in brackets are now removed from stored answers (M-21, merged `63cc45d`); the live stream still shows them. | — |
| 5 | Workflow completion (UX) | Playwright e2e: 33 passed | `docs/PROGRESS.md` N8a entry | A refused first send leaves an empty conversation. Focus is lost when the composer is disabled. A run that times out or errors now stores a reply (M-17, merged `2095b4f`). | — |
| 6 | Performance and reliability | No latency or load measurement exists | — | History now fits a 1500-token budget (M-19, merged `49402cf`), so a long chat answers after a search; a turn with two tool calls or a digit-heavy 4000-char question can still stop with `token_budget`. A missing `GROQ_API_KEY` fails on the first chat, not at startup. Readiness returns 503 on an unmigrated database. | M-22. |
| 7 | Security and tenant isolation | Foreign-org 404 tests in the API suite. Authenticated JSON is `no-store` (merged `e3fc2c1`). | `api/tests`, `docs/PROGRESS.md` | No RateLimit headers, no Origin check, no rate limit on register, replay or the password check. Session and CSRF are not rotated after a password change. | Each of these changes the security model, so each needs the author's approval. |
| 8 | Evaluation coverage | Retrieval v1 60 and v2 178 cases, answer 24, agent 22 | `api/evals/datasets/*.jsonl` | A failed eval returns 201. A stored verdict is now reused only when every judge input is identical (M-29, merged `849af0f`). A suite exception dropped scored rows (fixed, merged `e3fc2c1`). v2 runs from the CLI only. | Exposing v2 through `POST /evaluations` changes the API contract, so it needs approval, as does M-13. |

## Blocked on the author

- Real-model evaluation (Groq quota).
- The security-model items in row 7.
- M-13: changing the status code a failed eval returns is an API contract change.
