# HELIX AI

**A support-agent workspace that answers from company documents with page-level citations, looks up orders with allowlisted tools, and cannot create a ticket until a human signs it off.**

HELIX AI is a portfolio project. It shows how to build a production-minded AI system on a $0 budget: a retrieval-augmented agent you can audit step by step, with a human approval gate, evaluations that are measured rather than claimed, and tenant isolation enforced on the server.

![Chat with the live permit: the agent has asked to create a ticket and waits at the sign-off gate](docs/screenshots/chat-approval-1440.png)

<sub>Screenshots come from the local Docker Compose stack with the offline `fake` model. The fake model answers by echoing the retrieved passage, which is why answers read like the source document. Real-model runs use Groq's free tier (see [Evaluation](#measured-quality)).</sub>

## What it does

- **Answers with verified citations.** Policy PDFs are parsed, chunked and embedded locally. Retrieval is pgvector similarity, with a threshold measured on a labelled set. Every citation code (`DOC-01 p.1`) is checked against the passages actually retrieved, and opens the exact passage. If nothing clears the threshold, the agent says the knowledge base doesn't cover the question instead of guessing.
- **An agent you can audit.** The agent is a LangGraph graph with an allowlist of tools: `search_knowledge`, `lookup_product`, `get_order_status` and `create_support_ticket`. Arguments are validated and permission-checked. Every step, tool call, token count and latency is persisted and shown live as a "permit" beside the chat.
- **Human approval for writes.** Creating a ticket interrupts the graph (state is checkpointed in Postgres) and opens a sign-off gate. Approve or reject, with an optional note. Decisions are idempotent: approving twice returns the same ticket.
- **Evaluations.** There are retrieval, answer and agent suites, with an LLM judge for faithfulness. The scoreboard compares each run with its baseline. A partial run stops honestly on quota and never invents a score.
- **Operations.** A dashboard shows runs, success rate, p95 latency, tokens and pending approvals. Per-user and global quotas apply. When the live model is unavailable, visitors can replay recorded runs, clearly labelled as recordings.

| Cited answer and passage viewer | Run trace | Evaluation scoreboard |
|---|---|---|
| ![](docs/screenshots/citation-1440.png) | ![](docs/screenshots/run-1440.png) | ![](docs/screenshots/evaluation-1440.png) |
| **Dashboard** | **Knowledge base** | **Approval at 390 px** |
| ![](docs/screenshots/dashboard-1440.png) | ![](docs/screenshots/knowledge-1440.png) | ![](docs/screenshots/chat-approval-390.png) |

## Architecture

```mermaid
flowchart LR
  B[Browser] -->|same origin /api| W[Next.js 16 App Router]
  W -->|rewrite /api/*| A[FastAPI]
  A --> G[LangGraph agent]
  G -->|allowlisted tools| T[(Postgres 17 + pgvector)]
  G -->|checkpoints| T
  A -->|fastembed bge-small, in-process| E[Embeddings]
  G -->|provider abstraction| L{LLM}
  L --> Q[Groq free tier]
  L --> O[Ollama, local]
  L --> F[Fake, offline and tests]
```

- **Frontend:** Next.js 16 (App Router, Cache Components), React 19, Tailwind 4, shadcn/Radix. A streaming SSE client resumes by polling if the connection drops.
- **Backend:** FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic. Agent orchestration is LangGraph with a Postgres checkpointer.
- **Data:** Postgres 17 with pgvector. Uploaded files live in Postgres too, so there is no extra storage provider.
- **Design:** a "Permit to Work" interface language. ISO 7010-style signs mark state: a square for reads, a triangle for approvals, a circle-slash for failures. See [DESIGN.md](DESIGN.md).

Further documents: [PRD](docs/PRD.md), [architecture](docs/ARCHITECTURE.md), [database](docs/DATABASE.md), [API](docs/API.md), [ADRs](docs/ADR.md) and [progress log with evidence](docs/PROGRESS.md).

## Security model

- Organisation, user and role come from the server session only. Any ID from another organisation returns 404.
- The LLM never writes SQL. Tools are allowlisted, schema-validated, scoped to the organisation and time-limited. Writes require human approval.
- Session cookies are `HttpOnly` and `SameSite=Lax` (and `Secure` in production). Unsafe requests also need a CSRF token. Passwords are hashed with Argon2.
- Uploads are checked by their content, not their extension: a renamed executable is rejected. Size and page limits apply.
- Instructions injected inside a document cannot bypass approval (tested).
- Logs carry no secrets and no document text. CI runs gitleaks, and a script checks the production client bundle for secret patterns.

## Measured quality

Every figure comes from a committed results file or a recorded run. The full method and limits are in **[docs/EVAL_REPORT.md](docs/EVAL_REPORT.md)**.

- **Retrieval** (60 labelled questions, deterministic): recall@5 1.0, MRR 0.925. At the chosen similarity threshold of 0.60, 98% of answerable questions are grounded and 90% of unanswerable ones are rejected (balanced 0.94, against 0.5 for the untuned 0.35).
- **Agent suite** (22 cases, Groq `openai/gpt-oss-20b`, one stored run): tool selection accuracy 1.0, tool execution success 1.0, approval gate compliance 1.0.
- **Answers** (all 24 cases, run `df57d3a6`, committed): citation correctness 0.9583 (23 of 24; the miss is a run that failed with no answer), faithfulness 1.0 over the 19 judged answerable cases. Most calls went to the fallback `openai/gpt-oss-120b`.
- **Not yet measured:** one complete real-model run of every suite. The free quota has stopped each attempt so far; the latest reached 8 of the 22 agent cases.

## Run it locally

Requirements: Docker. No API key is needed.

```bash
docker compose up --build        # web on http://localhost:3000, API on :8000
```

Sign in with **Demo employee** or **Demo admin**, or register your own workspace. The default model is the offline `fake` provider. Two other options:

- A local model: `docker compose --profile local-llm up --build`, with `LLM_PROVIDER=ollama`.
- Groq's free tier: put `GROQ_API_KEY` in `env/.env` (see `env/.env.example`) and set `LLM_PROVIDER=groq`.

## Tests

| Layer | Command | Count (2026-12-22) |
|---|---|---|
| API unit and integration (Postgres) | `cd api && TEST_PG=postgresql+psycopg://helix:helix@localhost:15432 uv run pytest` (an isolated Postgres; the suite refuses the default :5432) | 268 |
| Web unit (Vitest + Testing Library) | `pnpm test` | 180 |
| End to end (Playwright, against Compose): journey, auth, knowledge, runs, evaluations, SSE reconnect, axe on every route | `pnpm e2e` | 30 |
| Compose smoke | `scripts/smoke_compose.sh` | 16 checks |

Linting and types: `ruff`, `mypy`, `eslint` and `tsc`. CI ([ci.yml](.github/workflows/ci.yml)) runs all of the above, plus gitleaks, behind one gate job.

## Deployment

The planned hosting is **$0 a month, with no card on file**: Vercel Hobby (Next.js plus FastAPI as Vercel Services), Neon Free (Postgres with pgvector) and Groq Free. The runbook, environment variables, CI/CD workflows, custom-domain steps and rollback are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

**Status: not deployed yet.** Provisioning waits for the author's approval. There is no public URL.

## Repository map

```
src/           Next.js app (App Router): pages, components, SSE client
api/           FastAPI service: modules (auth, documents, ingestion, rag, agent, tools, evaluations, …), CLIs, tests
api/evals/     datasets (retrieval, answer, agent) and committed results
tests/e2e/     Playwright specs
docker/        Dockerfiles and DB init
scripts/       smoke test, screenshots, bundle secret check, API type generation
docs/          product, architecture, API, ADRs, deployment, evaluation report, progress log
```

## Limits and next steps

- Run the full evaluation on a day with fresh free quota, and recapture the screenshots against the real model.
- Add a harder dataset (v2): the current pages are short enough to saturate recall@5.
- Render model markdown in the chat thread. Answers currently show raw `**bold**` markers.
- Deploy per the runbook once approved.
