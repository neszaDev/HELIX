# HELIX status and roadmap

This is the current implementation status for the public portfolio documentation. “Implemented” means the capability exists in this repository; it does not mean it is deployed or independently audited. The benchmark limitations are in [EVAL_REPORT.md](EVAL_REPORT.md).

## Implemented

- Next.js workspace with dashboard, Knowledge, chat, Agent Runs, Evaluations, and Settings pages.
- FastAPI service with registration/login, server-side sessions, CSRF checks, employee/admin roles, and organization-scoped resource access.
- PDF and TXT upload, bounded extraction, page-aware chunking, local FastEmbed embeddings, PostgreSQL persistence, and pgvector retrieval.
- Chat agent using LangGraph, streaming events, a four-tool allowlist, persisted run/tool telemetry, and resumable approval for support-ticket writes.
- Citation validation against retrieved sources, retrieval/answer/agent evaluation flows, dashboard metrics, and read-only recorded showcase replays.
- Docker Compose local runtime, Alembic migrations, automated test suites, and GitHub Actions workflow configuration.

## Current limitations

- No public deployment or hosted demo has been created.
- The default `fake` provider is deterministic and offline. Ollama and Groq are optional integrations, not a managed model service.
- Product, order, and support-ticket data are simulated. No external CRM, OMS, or ticketing system is connected.
- Ingestion runs inside the upload request and original files are stored in PostgreSQL. There is no background worker or object-storage adapter.
- Retrieval v2 is a synthetic portfolio benchmark. It reports weak no-answer rejection and poor Thai query handling with the current English embedding model; it is not evidence of production performance.
- Evaluation results are limited by synthetic corpora, provider quotas, and incomplete real-model suite coverage. See the evaluation report before drawing conclusions from scores.
- No license has been selected. Public visibility does not grant reuse rights.
- No independent security review, certification, or production operations exercise has been completed.
- No verified zero-cost deployment path currently satisfies persistent data, reliable API access, and background ingestion together. See [deployment feasibility](DEPLOYMENT.md) and [free-tier research](FREE_TIER_RESEARCH.md).

## Next engineering milestones

### In progress / next

- Design a durable ingestion queue and worker lifecycle. This is the first architectural decision needed before a public deployment can meet the background-processing requirement.
- Improve retrieval behavior on harder no-answer and cross-tenant cases, then add a broader multilingual embedding strategy.
- Expand reproducible answer and agent evaluations, including a complete run of approval cases with a configured real model.
- Improve chat answer rendering and make retrieval limitations clearer in the user experience.

### Planned

- Add a background ingestion worker and object-storage adapter with explicit retention and access rules.
- Replace simulated business repositories with a documented integration boundary and a test adapter for an external order or ticket system.
- Add deployment automation only after selecting and verifying a hosting architecture, database operations, secrets management, and rollback process.
- Add production-grade observability and operational runbooks before any public service launch.
- Select and apply a repository license after the owner reviews the reuse and patent terms.

## Historical planning documents

Earlier plans and dated implementation evidence remain in [PRODUCT_ROADMAP.md](PRODUCT_ROADMAP.md), [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), and [PROGRESS.md](PROGRESS.md). Those files preserve project history and may describe older branches or assumptions; this page is the current portfolio summary.
