# HELIX AI — Technical Requirements

Updated 2026-12-21. Versions were checked against npm and PyPI on that date. Hosting facts come from [FREE_TIER_RESEARCH.md](FREE_TIER_RESEARCH.md). Decisions marked ADR-xxxx are in [ADR.md](ADR.md).

## 1. Technology stack

| Layer | Choice | Version (floor) | Why | Alternatives considered |
|---|---|---|---|---|
| Web framework | Next.js (App Router) + React | 16.5 / 19.3 | Requested. Server components for data pages, route-level loading/error states, rewrites for a single origin | Remix, Vite SPA (no SSR or rewrites story on Vercel) |
| Language (web) | TypeScript | the version `create-next-app` 16.5 pins (TS 7.x is new; adopt it only if `next build` + ESLint pass) | Typed API client generated from OpenAPI | — |
| Styling / UI | Tailwind CSS 4 + shadcn/ui (copied components) | 4.3 / CLI 4.24 | Requested. Accessible Radix primitives, restyled to the Permit-to-Work world | MUI, Mantine (heavier, harder to restyle) |
| Charts | Recharts | 3.11 | Requested. Enough for eval and usage charts | visx (more code) |
| Validation (web) | Zod | 4.6 | Form validation with shadcn Form | — |
| API | FastAPI + Uvicorn | 0.168 / 0.58 | Requested. Async, OpenAPI out of the box, native `StreamingResponse` for SSE, documented on Vercel | Django Ninja, Litestar |
| Models / settings | Pydantic v2 + pydantic-settings | 2.14 | Request validation, tool schemas, typed config | — |
| ORM / migrations | SQLAlchemy 2 (async) + Alembic | 2.1 / 1.20 | Requested. Explicit SQL for pgvector queries | SQLModel (thin wrapper, adds little) |
| DB driver | psycopg 3 (+ `pgvector` adapter) | 3.3 / 0.5 | The LangGraph Postgres checkpointer needs psycopg 3, so one driver serves both | asyncpg (would mean two drivers) |
| Agent | LangGraph + `langgraph-checkpoint-postgres` | 1.3 | Requested. `interrupt()` + Postgres checkpointer give durable human-in-the-loop across serverless requests | Hand-rolled loop (no durable pause), CrewAI (multi-agent, out of scope) |
| LLM clients | `langchain-groq`, `langchain-ollama`, `langchain-core` | 1.2 / 1.2 / 1.9 | LangGraph consumes `BaseChatModel`; these *are* the provider abstraction (ADR-0009) | LiteLLM (adds a proxy layer) |
| Embeddings | fastembed, `BAAI/bge-small-en-v1.5` | 0.10 | 384-dim, 67 MB, CPU/ONNX, in-process, no rate limit, data stays in the app, fits Vercel's 500 MB Python bundle (ADR-0007) | Gemini embeddings (free tier trains on data, not allowed for EEA/UK users), nomic 768 (bundle too big) |
| PDF extraction | pypdf | 7.4 | Pure Python, per-page text | PyMuPDF (AGPL), unstructured (heavy) |
| Passwords | argon2-cffi (Argon2id) | 25.1 | OWASP-recommended | bcrypt |
| SSE | FastAPI `StreamingResponse` | — | Built in; sse-starlette not needed | sse-starlette |
| HTTP client (tests) | httpx | 0.29 | FastAPI `AsyncClient` tests | — |
| Lint / types (py) | ruff, mypy | 0.17 / 2.5 | Fast, one tool for lint and format | flake8 + black |
| Tests | pytest, Vitest, Playwright | 9.2 / 5.1 / 1.66 | Requested | Jest |
| DB | PostgreSQL 17 + pgvector ≥ 0.8 | `pgvector/pgvector:pg17` locally; Neon in production | Requested. Iterative HNSW scans for filtered search | Qdrant (another service) |
| Runtime | Node 22 LTS for builds (local has 26), Python 3.12 | — | 3.12 is the safest Vercel Python runtime and has wheels for every dependency; checked at bootstrap | — |
| Containers | Docker Compose | — | Requested; local MVP | — |
| CI | GitHub Actions | — | Free for public repos | — |

Deviations from the requested stack: **none removed**. Added: `langgraph-checkpoint-postgres` (durable approvals), fastembed (free embeddings). Skipped: Storybook (decided by the author), sse-starlette, a separate LLM-abstraction library, `packages/shared-types` (types are generated from OpenAPI into `src/lib/api/schema.d.ts` with `openapi-typescript`, so nothing is hand-maintained in two places).

## 2. Repository layout (confirmed by the author)

```
.claude/      agent instructions (CLAUDE.md), project skills
.github/      workflows: ci.yml, eval.yml, maintenance.yml (keep-alive, demo reset, backup)
.vscode/      settings, recommended extensions
api/          FastAPI service
  app/  main.py · core/ (config, security, deps, errors, logging) · modules/<auth|documents|ingestion|rag|agent|tools|conversations|evaluations|metrics|showcase>/ · infrastructure/<db|llm|embeddings|storage>/
  migrations/ tests/ pyproject.toml
docker/       api.Dockerfile, web.Dockerfile, db/init.sql
docs/         this documentation set
env/          .env.example (local), .env.production.example
evals/        datasets/*.jsonl, fixtures/ (seed docs), README
public/       static assets
scripts/      seed.py, reset_demo.py, run_eval.py, record_showcase.py, maintenance.py
src/          Next.js app: app/ components/ lib/
tests/        Playwright e2e
docker-compose.yml · vercel.json · package.json · README.md
```

## 3. System and runtime requirements

- Local: Docker Desktop (Compose v2), 4 GB of RAM free for Docker (8 GB with the Ollama profile), Node ≥ 22, pnpm, Python 3.12 via uv (for running tests outside Docker).
- Production: one Vercel Hobby project (Next.js + FastAPI via Services, Beta), Neon Free, Groq free API key, a GitHub repo.
- Python function constraints on Vercel: read-only filesystem except `/tmp`, 2 GB memory / 1 vCPU, 300 s max duration, 4.5 MB request body, 500 MB uncompressed bundle. The fastembed model files are bundled at build time into `api/models/`, not downloaded at runtime.

## 4. API requirements

The REST + SSE contract is in [API.md](API.md). The OpenAPI schema is generated by FastAPI, and the TypeScript types are generated from it in CI. The CI job fails when generated types drift from what is committed.

## 5. Security requirements

| Area | Requirement |
|---|---|
| Passwords | Argon2id (argon2-cffi defaults, ≥ 64 MiB memory cost). Minimum 12 chars; checked against a small common-password list |
| Sessions | Opaque 256-bit token in an HttpOnly, Secure, SameSite=Lax cookie; SHA-256 stored server-side; 7-day absolute and 24 h idle expiry; rotated on sign-in and password change (ADR-0003) |
| CSRF | Double-submit token bound to the session row; required on all unsafe methods |
| Brute force | Sign-in limited to 5 per 15 min per (IP hash, email); generic error message |
| Authorization | Roles are checked in FastAPI dependencies; tenant scoping lives in repositories (DATABASE.md §5) |
| Tools | Allowlist, Pydantic arguments with `extra="forbid"`, backend-injected context, per-tool timeout, approval gate for writes, idempotency key `sha256(run_id + tool_call args)` |
| Prompt injection | Retrieved text goes into a delimited context block marked as data. The system prompt forbids following instructions found in documents. Tools can't escalate scope whatever the model asks; the backend enforces it |
| Uploads | Size cap; magic-byte sniff (`%PDF-`, UTF-8 text); encrypted PDFs rejected; page cap; text-only extraction (no rendering); filename used for display only |
| Secrets | Env vars only; `env/*.example` committed with placeholders; gitleaks runs in CI; nothing secret in `NEXT_PUBLIC_*` |
| Headers | CSP, HSTS (production), frame-ancestors none, nosniff, Referrer-Policy (API.md §3) |
| Demo | Seeded data can't be deleted; demo users can't change credentials; tickets are approval-gated; nightly reset |
| Dependencies | Lockfiles committed (`pnpm-lock.yaml`, `uv.lock`); `pnpm audit` and `pip-audit` in CI (report only) |

## 6. Authentication and authorization

Covered by API.md §1–2 and ADR-0003. Roles: ADMIN (documents write, evaluations, org-wide runs and approvals, AI settings) and EMPLOYEE (chat, own runs, approving their own pending ticket, reading documents and tickets).

## 7. Data isolation

Organisation-scoped repositories and a 404-on-foreign-ID policy (DATABASE.md §5). A cross-tenant test suite runs every endpoint and every tool as user B against org A's IDs.

## 8. AI provider integration

- **Chat / agent:** `infrastructure/llm/factory.py` returns a LangChain `BaseChatModel` for the active provider: `groq` (production), `ollama` (local, Compose profile `local-llm`), or `fake` (deterministic, for tests and CI). Configured with `LLM_PROVIDER`, `LLM_MODEL`, `LLM_FALLBACK_MODELS` (comma list, same provider).
- **Model choice:** start with `openai/gpt-oss-20b` on Groq (tool calling, strict JSON schema), with `qwen/qwen3.8-27b` and `openai/gpt-oss-120b` as same-provider fallbacks when one returns 429. The final default is picked by the agent eval, not assumed.
- **Quota protection:** a circuit breaker per (provider, model) opens on 429 or quota errors until `Retry-After` or the next UTC day. A global daily counter stops calls before the free cap. When every configured free model is open, the API returns `quota_exceeded` and the UI offers replay (ADR-0009). There is no paid provider in code, so a paid fallback is impossible.
- **Token caps:** `AGENT_MAX_TOKENS_PER_RUN`, `LLM_MAX_OUTPUT_TOKENS`, a context budget for RAG (5 chunks × ≤ 400 tokens ≤ 2k).
- **Local fallback:** Ollama with a tool-calling model that fits 8 GB (candidate `qwen3:4b`, verified at the Day 5 task). Gemini is not used, because of its free-tier training use and its EEA/UK restriction.

## 9. Embedding provider

fastembed `BAAI/bge-small-en-v1.5`: 384 dimensions, cosine, 512-token input window, English. `EMBEDDING_MODEL` and `EMBEDDING_DIM` live in settings, and startup refuses to run if the DB column dimension differs. Query and passage prefixes follow the model card.

Chunking: `CHUNK_TOKENS=400`, `CHUNK_OVERLAP=60`, chosen by the v1 baseline eval (`api/evals/results/`). Because bge-small truncates at 512 tokens, a 700-token chunk would be embedded only partly. The eval compared 700/100 (requested) with 400/60 (fits the window) under a rule fixed before the runs: highest mean recall@5 on positives, then higher negative rejection, then the config that fits the window. Both configs scored the same on every metric because no demo page exceeds 299 tokens, so each page is one chunk either way. The tie-break chose 400/60. The choice is therefore a safety margin for longer user documents, not a measured win. A 200/30 run, recorded for sensitivity only, raised MRR from 0.925 to 0.943 and precision@5 from 0.212 to 0.288 at the same recall. Token counts use the embedding model's own tokenizer.

## 10. Vector database

pgvector `vector(384)`, HNSW cosine (`m=16`, `ef_construction=64`), `hnsw.iterative_scan = relaxed_order`, `hnsw.ef_search = 40`. Retrieval: `TOP_K=5`, `SIMILARITY_THRESHOLD=0.60`, chosen by sweeping 0.30–0.80 and taking the highest balanced accuracy, with ties going to the lower value. At 0.60, 98% of answerable questions clear the threshold (49 of 50) and 90% of unanswerable ones are rejected (9 of 10); balanced accuracy is 0.94. At the initial 0.35, no unanswerable question was rejected. The threshold was tuned on the same 60 cases it is reported on, so expect it to do worse on new questions. An answer is grounded only if at least one chunk clears the threshold; otherwise the agent returns the insufficient-context reply.

## 11. File storage

Original files are stored in Postgres (`document_files`, BYTEA), up to 4 MB each (ADR-0008). Demo budget: 50 docs × 4 MB = 200 MB of Neon's 1 GB. Locally they go in the same table, so there is a single code path.

## 12. Background processing

There are no background workers in the MVP. Serverless functions can be frozen after they respond, so work is done inside requests:
- Ingestion runs inside the upload request (≤ 4 MB, ≤ 200 pages, well under 300 s). The status row goes PENDING → PROCESSING → READY/FAILED, so other viewers see progress, and a crash mid-way leaves PROCESSING. That state is reaped to FAILED after 10 min, so it can be retried.
- Evaluations run as a CLI (`scripts/run_eval.py`) in GitHub Actions or locally. `POST /evaluations` runs only the retrieval suite in the request (no LLM, ~seconds). LLM suites are CLI-only, to protect the quota.
- Maintenance runs in GitHub Actions cron: demo reset, session purge, keep-alive ping, backup.

## 13. Logging and observability

- Structured JSON logs (stdlib `logging` + a JSON formatter), one line per request: `request_id, method, path, status, latency_ms, user_id, org_id`. Document text, prompts and secrets are never logged.
- Every LLM call writes an `llm_calls` row (provider, model, tokens, latency, status). Every tool call writes a `tool_calls` row. Every run writes an `agent_runs` row. The dashboard and trace UI read these tables. Error monitoring uses the same tables plus Vercel's built-in function logs; no paid APM (Sentry's free tier was considered and is optional via `SENTRY_DSN`, off by default).

## 14. Testing strategy

| Level | Tool | Scope | Runs in |
|---|---|---|---|
| Unit | pytest | chunker, citation validator, tool arg validation, quota/circuit breaker, auth crypto | CI, every push |
| Integration | pytest + Postgres service container | repositories, tenant isolation, ingestion with real pgvector, the agent graph with the `fake` LLM (interrupt/resume, idempotency, max iterations) | CI |
| API security | pytest | cross-org 404s, CSRF, session expiry, upload rejection, demo restrictions | CI |
| Frontend | Vitest + Testing Library | forms, SSE parser, trace and approval components, loading/empty/error states | CI |
| E2E | Playwright | the master-prompt journey against Compose with the `fake` LLM | CI |
| Eval | `scripts/run_eval.py` | retrieval suite in CI; answer and agent suites run manually with Groq or Ollama, results committed to `evals/results/` | CI (retrieval) / manual |

Gates: `ruff`, `mypy --strict` on `api/app`, `eslint`, `tsc --noEmit`, `alembic upgrade head` on an empty DB, `next build`, and the tests above.

## 15. Deployment requirements

Covered in [DEPLOYMENT.md](DEPLOYMENT.md): Vercel Services primary, Render Free fallback, Neon, Groq, and Cloudflare DNS when the domain is chosen.
