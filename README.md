# HELIX

**An AI support workspace that grounds answers in company documents, records agent actions, and requires human approval before creating a ticket.**

HELIX is an engineering portfolio project exploring how retrieval, tool-using agents, and operational controls fit into a full-stack product. It uses a fictional retailer and synthetic demo data. It is not a hosted service or a production readiness claim.

> **Demo:** Coming soon. HELIX has no verified public deployment. Run the application locally with Docker Compose.

## Product tour

The screenshots below show the current local implementation using synthetic demo data. Model output depends on the configured provider; the default `fake` provider is deterministic and offline. Some chat and approval screens show recorded demo runs.

| Overview and run analytics | Knowledge management |
| --- | --- |
| ![Dashboard with run activity, latency and knowledge health](docs/assets/screenshots/dashboard-1440.png) | ![Knowledge documents with ingestion status](docs/assets/screenshots/knowledge-1440.png) |

| Chat answer and citations | Agent run trace |
| --- | --- |
| ![Chat answer with source citations](docs/assets/screenshots/chat-answer-1440.png) | ![Agent run details and tool trace](docs/assets/screenshots/run-1440.png) |

| Human approval | Evaluation details |
| --- | --- |
| ![Ticket proposal waiting for human approval](docs/assets/screenshots/chat-approval-1440.png) | ![Retrieval evaluation metrics](docs/assets/screenshots/evaluation-1440.png) |

![Account and AI configuration settings](docs/assets/screenshots/settings-1440.png)

## What HELIX does

- **Document-grounded chat:** accepts PDF and TXT files, extracts text by page, chunks and embeds it, then retrieves tenant-scoped passages with pgvector.
- **Citations:** answers can cite document codes and pages. A deterministic validator removes references that were not in the retrieved set.
- **Auditable agent workflow:** a LangGraph agent can search knowledge, look up products or orders, and propose a support ticket through an allowlisted tool registry.
- **Human approval for writes:** ticket creation pauses for a user decision. The graph checkpoint is stored in PostgreSQL and an approved write is idempotent.
- **Evaluation and operations:** retrieval and answer/agent evaluation flows, run traces, provider usage, approval state, and dashboard activity metrics are persisted.
- **Administration:** session-based sign-in, organization scoping, roles, quotas, AI settings, and a read-only seeded demo workspace.

## Architecture

```mermaid
flowchart LR
  U[Browser] -->|same-origin requests| W[Next.js 16 frontend]
  W -->|/api rewrite| A[FastAPI API]
  A -->|session and role checks; org-scoped services| M[Application modules]
  M --> I[Ingestion and embeddings]
  M --> R[RAG retrieval and citations]
  M --> G[LangGraph agent and allowlisted tools]
  I --> DB[(PostgreSQL 17 + pgvector)]
  R --> DB
  G --> DB
  G --> L{LLM provider}
  L --> F[Fake: offline default]
  L --> O[Ollama: optional local]
  L --> Q[Groq: optional external API]
```

The current local runtime is Docker Compose: web, API, and PostgreSQL with pgvector. Ollama is optional. Model providers are configurable; Groq requires the developer to supply a key. See [architecture details](docs/ARCHITECTURE.md) and the [RAG flow](docs/ARCHITECTURE.md#rag-pipeline).

### RAG in brief

1. Validate a PDF or TXT upload and extract text, preserving PDF page numbers.
2. Normalize and split text into token-bounded chunks, then embed with FastEmbed `BAAI/bge-small-en-v1.5` (384 dimensions).
3. Store chunk text and vectors in PostgreSQL. At query time, embed the question and retrieve top-k ready chunks scoped to the caller’s organization.
4. Pass qualifying passages as untrusted context to the configured chat model.
5. Validate citations against the retrieved passage set before persisting the answer.

### Agent workflow

The LangGraph state machine chooses from four tools: `search_knowledge`, `lookup_product`, `get_order_status`, and `create_support_ticket`. Tool arguments are schema-validated and permissions are checked using server-derived user and organization context. A ticket write interrupts the graph for approval; read tools do not. Run and tool-call records make the path inspectable in the UI.

## Technology

| Area | Implementation |
| --- | --- |
| Web | Next.js 16 App Router, React 19, TypeScript, Tailwind CSS 4 |
| API | FastAPI, Python 3.12, Pydantic, SQLAlchemy async |
| Agent | LangGraph with persisted PostgreSQL checkpoints |
| Database | PostgreSQL 17, pgvector, Alembic migrations |
| Embeddings | FastEmbed, `BAAI/bge-small-en-v1.5` |
| Providers | Offline fake provider by default; optional local Ollama or Groq |
| Tests | Vitest, Playwright, pytest, Ruff, mypy, ESLint, TypeScript |

## Run locally

Prerequisites: Docker with Compose, Git, and (for frontend tests or direct development) Node.js 22 with pnpm 11. For backend tests or direct API development, install `uv`.

```bash
git clone https://github.com/neszaDev/HELIX.git
cd HELIX
cp env/.env.example env/.env
docker compose up --build
```

Open [http://localhost:3000](http://localhost:3000). The API is on port 8000 and PostgreSQL is on port 5432, bound to loopback. The API container applies Alembic migrations and seeds the fictional demo workspace at startup. Choose **Demo employee** or **Demo admin** on the sign-in page. The default model provider is `fake`, so no API key is needed.

`env/.env` is local configuration and is ignored by Git. The tracked `env/.env.example` contains placeholders and development defaults only. For a local Ollama provider, use the `local-llm` Compose profile and configure `LLM_PROVIDER=ollama`. To use Groq, set `LLM_PROVIDER=groq` and provide `GROQ_API_KEY` in your local `env/.env`.

See [Development](docs/DEVELOPMENT.md) for setup variants, commands, tests, and troubleshooting.

## Tests and checks

```bash
pnpm install --frozen-lockfile
pnpm test
pnpm lint
pnpm typecheck
pnpm e2e

cd api
uv sync --frozen
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy app
```

End-to-end tests and the API integration suite expect the configured local test services; read [Development](docs/DEVELOPMENT.md) before running them. CI configuration is in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## Current limitations

- There is no public hosted demo or deployment.
- The included retail policies, products, and orders are fictional demonstration data.
- The offline fake model is useful for local flows, but it is not a real language model. Optional external providers have their own availability and quota limits.
- The retrieval-v2 benchmark is synthetic and exposes weaknesses: multilingual Thai queries are not represented well by the current English embedding model, and the similarity threshold does not reliably reject all no-answer cases. See the limitations and full methods in [the evaluation report](docs/EVAL_REPORT.md).
- Product and order tools use simulated database tables, not a live business system. Ingestion runs in the request and files are stored in PostgreSQL; object storage and background workers are future work.
- The repository includes engineering controls and tests, not a security certification or independent production audit.

## Roadmap

The current status and next milestones are in [docs/ROADMAP.md](docs/ROADMAP.md). Existing design history is preserved in [docs/PRODUCT_ROADMAP.md](docs/PRODUCT_ROADMAP.md) and [docs/PROGRESS.md](docs/PROGRESS.md).

## License

No license has been selected. Public visibility on GitHub does not grant permission to reuse, modify, or redistribute the code. A license can be added after the owner chooses one; see the [GitHub license guidance](https://choosealicense.com/).

## Repository map

```text
src/                 Next.js application
api/app/             FastAPI modules, agent, RAG, ingestion, and persistence
api/migrations/      Alembic migrations
api/evals/           Evaluation datasets, corpora, and recorded results
tests/e2e/           Playwright end-to-end coverage
docker/              Production Dockerfiles and database initialization
docs/                Product, architecture, development, evaluation, and roadmap docs
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Development](docs/DEVELOPMENT.md)
- [Roadmap and status](docs/ROADMAP.md)
- [Deployment feasibility](docs/DEPLOYMENT.md)
- [Free-tier research](docs/FREE_TIER_RESEARCH.md)
- [Database design](docs/DATABASE.md)
- [API design](docs/API.md)
- [Evaluation report](docs/EVAL_REPORT.md)
