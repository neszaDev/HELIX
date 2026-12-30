# HELIX architecture

This document describes the implementation in this repository. The supported local topology is Docker Compose; the deployment diagrams from earlier planning have been removed because no public deployment is configured. See [database design](DATABASE.md), [API design](API.md), and [development instructions](DEVELOPMENT.md) for details.

## Runtime and trust boundaries

```mermaid
flowchart LR
  B[Browser] -->|same origin| N[Next.js 16 App Router]
  N -->|/api/* rewrite| F[FastAPI]
  F --> S[Session, CSRF, role and organization checks]
  S --> MOD[Application modules]
  MOD --> PG[(PostgreSQL 17 + pgvector)]
  MOD --> EMB[FastEmbed in-process]
  MOD --> AG[LangGraph agent]
  AG --> TOOLS[Allowlisted tools]
  AG --> PG
  AG --> MODEL{Configured provider}
  MODEL --> FAKE[Fake provider: default]
  MODEL --> OLLAMA[Ollama: optional local]
  MODEL --> GROQ[Groq: optional external API]
```

Compose starts `web`, `api`, and `db`; all published ports bind to loopback. The optional `ollama` service is enabled with the `local-llm` profile. Next.js rewrites `/api/*` to FastAPI so browser requests stay same-origin. `API_ORIGIN` is read by Next.js configuration when the server starts in development or when a production image is built.

The browser is untrusted. FastAPI validates request schemas, session and CSRF state, role requirements, and organization ownership before calling application services. Tenant IDs used by services come from the authenticated session, not from agent arguments or request-selected organization IDs. Foreign-organization resources return 404.

## Frontend

`src/app` uses the Next.js App Router. The authenticated app layout provides shared navigation and page chrome; route groups separate authenticated product pages from sign-in and registration. Current product routes include dashboard, knowledge, chat, agent runs, evaluations, and settings. UI data access uses typed API clients and server-side proxy helpers; chat consumes a streamed event response from the API.

The frontend does not connect to PostgreSQL. Its same-origin `/api/*` calls are rewritten to FastAPI. The API schema is available at `/api/v1/openapi.json`; generated web types are maintained through the repository's API type generation script.

## Backend modules

FastAPI is organized under `api/app/modules/` around capabilities:

| Module | Responsibility |
| --- | --- |
| `auth` | Registration, login, logout, server-side sessions and current-user data |
| `documents` | Upload validation, document records and file/chunk read endpoints |
| `ingestion` | Text extraction, normalization, chunking and embedding pipeline |
| `rag` | Organization-scoped vector retrieval, context assembly and citation validation |
| `conversations` | Chat persistence and SSE entry point into the agent |
| `agent` | LangGraph state, run lifecycle, tool execution and approval resume |
| `tools` | Schemas and repository functions for knowledge, product, order and ticket tools |
| `evaluations` | Retrieval, answer and agent suites, case results and baseline comparisons |
| `metrics` | Dashboard aggregates over run, usage and knowledge records |
| `settings` | Admin-facing provider and retrieval configuration information |
| `showcase` | Read-only replay of selected persisted demonstration runs |

`api/app/core` owns settings, security dependencies, request/error handling, rate limiting, pagination, and streaming helpers. `api/app/infrastructure` owns the async database engine, embeddings, storage abstraction, and model-provider wrappers. SQLAlchemy models are imported through `api/app/models.py`; Alembic migrations live in `api/migrations/versions/`.

## Database and tenant boundaries

PostgreSQL 17 runs with the pgvector extension. Alembic owns schema changes. UUIDs identify records; tenant-owned rows include `organization_id` so application queries can filter directly. Database entities include organizations, users, sessions, documents and chunks, conversations and messages, agent runs, tool calls, provider-call telemetry, evaluations, simulated products/orders, and support tickets. See [DATABASE.md](DATABASE.md) for the schema and constraints.

Sessions use random browser tokens; only HMAC digests are stored. Passwords use Argon2id. Unsafe authenticated requests require a session-bound CSRF token. Authentication and organization scoping are enforced in FastAPI dependencies and repository/service queries. PostgreSQL fixed-window counters back quotas and rate limits across processes.

Uploaded file bytes are stored in the `document_files` table. This keeps list queries separate from payload reads, but it is not an object-storage implementation. The demo organization and its content are fictional; seeded demo documents are read-only to demo users.

## Document ingestion

```mermaid
flowchart LR
  UP[PDF or TXT upload] --> V[Validate type, bytes, size and page limit]
  V --> EX[Extract text per PDF page or decode TXT]
  EX --> NO[Normalize text]
  NO --> CH[Token-aware overlapping chunks]
  CH --> EM[FastEmbed bge-small-en-v1.5, 384 dimensions]
  EM --> STORE[(document_chunks: text, page, vector, metadata)]
```

The upload endpoint validates file content and limits before ingestion. PDF extraction keeps page numbers; TXT chunks have no page number. Text normalization handles Unicode normalization, line-break hyphenation, whitespace, and repeated page-edge headers/footers. Chunking uses the embedding model tokenizer and configurable token size/overlap. Embeddings are generated locally with FastEmbed and stored alongside chunk text, document identity, organization, and page metadata.

Ingestion currently happens within the upload request. The service places bounds on upload size, PDF pages, extracted text, and chunk count. A failed ingestion is recorded on the document and can be retried by an authorized admin. A background queue and object storage are not implemented.

## Retrieval and answer generation

```mermaid
flowchart TD
  Q[User question] --> AUTH[Authenticated conversation and organization]
  AUTH --> QE[Embed query with same FastEmbed model]
  QE --> SEARCH[pgvector cosine search: READY documents, same organization, top-k]
  SEARCH --> TH{Pass similarity threshold?}
  TH -->|No qualifying passages| EMPTY[Return insufficient-context result]
  TH -->|Qualifying passages| CTX[Build numbered context with document code and page]
  CTX --> PROMPT[Model receives question and untrusted retrieved context]
  PROMPT --> GEN[Generate answer]
  GEN --> VALIDATE[Keep only citation markers matching retrieved passages]
  VALIDATE --> OUT[Persist answer, citations and run telemetry]
```

Retrieval is initiated through `search_knowledge`, not directly by the model against the database. The query is embedded, then pgvector returns a top-k set filtered to ready documents belonging to the authenticated organization. Results below the configured similarity threshold are removed. If no result remains, the tool returns an insufficient-context response.

The agent receives the retrieved context as untrusted data. The citation validator only accepts document/page references in the retrieved set, canonicalizes accepted references, and drops unknown citations. This is a consistency control; it does not prove that every natural-language claim is entailed by a cited passage. The answer evaluation suite includes a model judge for faithfulness, with limitations documented in [EVAL_REPORT.md](EVAL_REPORT.md).

## Agent orchestration and approvals

The graph in `api/app/modules/agent/graph.py` loops between the model and tool node until it completes or reaches an iteration/token/time limit. Its context includes user, organization, and role from the authenticated server request. The model can request only registered tools with Pydantic argument schemas:

| Tool | Operation | Write behavior |
| --- | --- | --- |
| `search_knowledge` | Retrieve document passages | Read only |
| `lookup_product` | Search the fictional product catalog | Read only |
| `get_order_status` | Read a fictional order and its lines | Read only |
| `create_support_ticket` | Prepare a support ticket | Requires human approval |

The model cannot choose an organization, execute SQL, or bypass repository authorization. A proposed ticket creates an awaiting-approval tool call and interrupts the graph. LangGraph checkpoint state is stored in PostgreSQL; the approval endpoint resumes the same run. Only the approved branch executes the ticket insert, which uses an organization-scoped idempotency key. A rejection resumes without creating a ticket.

Runs, tool calls, and model-call metadata are persisted for the trace UI. The public reasoning summary is assembled from action steps; hidden model chain-of-thought is not stored or shown. Provider usage records include model, token counts, latency, and status, not prompt or response contents.

## Model providers

`api/app/infrastructure/llm/factory.py` supports `fake`, `ollama`, and `groq`. The default is `fake`; it allows local application flow without network access but is not generative AI. Ollama is an optional local service. Groq is an optional external provider that requires a locally supplied API key and is subject to that provider's availability and quotas. FastEmbed embeddings run locally and do not use the chat provider.

The provider wrapper records usage and applies a PostgreSQL-backed circuit breaker and configured quota. Provider behavior and test/evaluation evidence are described in [EVAL_REPORT.md](EVAL_REPORT.md); no full production workload or service-level performance has been measured.

## Security and implementation limits

- Authorization is enforced in the API from server-side session identity and organization scope.
- CSRF protection applies to unsafe authenticated requests; session cookies are HttpOnly and SameSite, with Secure enabled in production configuration.
- Uploads are type/content checked and bounded. Document content and model output are treated as untrusted input.
- The tool registry limits agent capabilities, and write tools pause at an explicit human approval boundary.
- The demo is not a production deployment, and this repository has no external security audit or certification.
- Product/order integrations are simulated. Retrieval quality has documented shortcomings, including English-focused embeddings and imperfect no-answer rejection on the synthetic v2 benchmark.
