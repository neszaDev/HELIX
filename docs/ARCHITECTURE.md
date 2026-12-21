# HELIX AI — System Architecture

Read with [ADR.md](ADR.md), [DATABASE.md](DATABASE.md) and [API.md](API.md).

## 1. High-level architecture

```mermaid
flowchart LR
  B[Browser] -->|HTTPS, one origin| E{{Vercel edge routing}}
  E -->|/*| W[Next.js 16 app<br/>RSC pages, shadcn UI]
  E -->|/api/*| A[FastAPI service<br/>Python 3.12]
  W -->|server fetch with session cookie| A
  A --> P[(Neon Postgres 17<br/>+ pgvector)]
  A --> M[[fastembed bge-small<br/>in-process]]
  A -->|HTTPS| G[Groq API<br/>free tier]
  GH[GitHub Actions] -->|CI, eval, cron: reset / keep-alive / backup| P
  GH -->|deploy| E
```

Locally, Docker Compose runs `web` (Next.js), `api` (FastAPI), `db` (`pgvector/pgvector:pg17`) and optionally `ollama` (profile `local-llm`). Next.js rewrites `/api/*` to `api:8000`, so the browser still sees one origin.

## 2. Module boundaries (FastAPI, `api/app/modules`)

```mermaid
flowchart TB
  subgraph core[core]
    cfg[config] --- sec[security: sessions, csrf, argon2] --- deps[deps: current_user, require_admin] --- err[errors: problem+json] --- log[logging + request id]
  end
  auth --> core
  documents --> ingestion
  ingestion --> emb[infrastructure/embeddings]
  ingestion --> store[infrastructure/storage]
  rag --> emb
  tools --> rag
  tools --> biz[business data: products, orders, tickets repos]
  agent --> tools
  agent --> llm[infrastructure/llm: factory, circuit breaker, usage]
  conversations --> agent
  evaluations --> rag
  evaluations --> agent
  metrics --> obs[(agent_runs, tool_calls, llm_calls)]
  showcase --> obs
```

| Module | Owns | Exposes |
|---|---|---|
| auth | users, sessions | `register, login, logout, current_user` |
| documents | documents, document_files | CRUD, `get_file` |
| ingestion | document_chunks | `ingest(doc_id)`: extract → normalise → chunk → embed → store |
| rag | (read only) | `retrieve(org, query, k) -> list[Chunk]`, `build_context`, `validate_citations` |
| tools | products, orders, support_tickets | the tool registry: four tools with schemas, permissions, timeouts |
| agent | agent_runs, tool_calls, checkpoints | `run(conversation, message) -> AsyncIterator[Event]`, `resume(run, decision)` |
| conversations | conversations, messages | the chat endpoints; delegates to agent |
| evaluations | evaluation_runs/results | `run_suite(dataset, config)` |
| metrics | (read only) | overview aggregates |
| showcase | (read only) | replay of recorded runs as SSE |

Rule: a module reads and writes its own tables. Others call its service functions. Infrastructure has no knowledge of modules.

## 3. RAG pipeline

```mermaid
flowchart LR
  subgraph Ingestion [Ingestion, in the upload request]
    U[Upload ≤4 MB] --> V[Validate: size, magic bytes, encrypted?, page cap]
    V --> X[pypdf per-page text / UTF-8 decode]
    X --> N[Normalise: NFKC, de-hyphenate, collapse whitespace, strip headers repeated on ≥50% of pages]
    N --> C[Chunk: token windows, CHUNK_TOKENS / CHUNK_OVERLAP, split on paragraph then sentence, page kept per chunk]
    C --> EM[Embed passages in batches of 32]
    EM --> S[(document_chunks)]
  end
  subgraph Retrieval [search_knowledge tool]
    Q[Question] --> QV[Validate 3–1000 chars] --> QE[Embed query] --> VS[pgvector top-k, org-scoped, READY docs]
    VS --> TH{best score ≥ threshold?}
    TH -- no --> IC[insufficient_context result]
    TH -- yes --> CB[Context block: numbered sources with codes DOC-xx p.n]
  end
  CB --> GEN[LLM answer citing codes like DOC-04 p.3]
  GEN --> CV[Citation validator: keep only codes present in retrieved set, drop the rest, flag answer if none remain]
  CV --> OUT[Answer + citations]
```

Grounding rules (from PRD AC3–AC4):
- The context block marks retrieved text as untrusted data.
- The system prompt requires citing a code for every claim taken from the documents, and an explicit "not in the knowledge base" when retrieval comes back empty.
- The validator is deterministic. Model-written citations to anything outside the retrieved set are removed, and the event is counted in `metadata.dropped_citations`, which the eval reports.

## 4. Agent architecture (LangGraph)

```mermaid
stateDiagram-v2
  [*] --> agent
  agent --> route
  route --> tools: tool calls and iterations < max
  route --> finalize: no tool calls
  route --> finalize: iteration or token budget hit
  tools --> approval: write tool (create_support_ticket)
  tools --> agent: read tools done
  approval --> execute_write: approved (resume)
  approval --> agent: rejected (resume, tool result is "rejected by user")
  execute_write --> agent
  finalize --> [*]
```

- **State:** `messages`, `iterations`, `token_usage`, `citations`, `run_id`, `org_id`, `user_id`, `role` (the last three come from the session and are never model-editable).
- **agent node:** the chat model with `bind_tools(ALLOWLIST)` and a system prompt containing the tool rules and an org-specific glossary.
- **tools node:** for each call: look the name up in the allowlist, validate the arguments with Pydantic (on failure, return the error to the model as the tool result and mark the call FAILED), check permissions, run with `asyncio.timeout(TOOL_TIMEOUT_S)`, persist the `tool_calls` row, and emit the `step` and `step_result` events.
- **approval node:** persists the call as AWAITING_APPROVAL with an idempotency key, then calls `interrupt(payload)`. The Postgres checkpointer saves the graph, the request ends, and the run status becomes AWAITING_APPROVAL. `POST /approve` resumes with `Command(resume={"decision": "approve", ...})` on the same `thread_id`, which may run on a different serverless instance.
- **execute_write:** `INSERT … ON CONFLICT (organization_id, idempotency_key) DO NOTHING RETURNING`, then a select. A repeated approval or a retry yields the same ticket.
- **finalize:** citation validation, the assistant message row, `agent_runs` totals, and a **reasoning summary built deterministically from the steps** ("Searched knowledge (3 sources) → looked up ORD-1042 → proposed ticket → approved"). No hidden chain-of-thought is stored or shown, and no extra LLM call is spent.
- **Limits:** `AGENT_MAX_ITERATIONS=6`, `AGENT_MAX_TOKENS_PER_RUN=12000`, `TOOL_TIMEOUT_S=10`, `RUN_TIMEOUT_S=120` (under the 300 s function cap and the 120 s fallback proxy cap).

Tools:

| Tool | Args (Pydantic) | Class | Behaviour |
|---|---|---|---|
| `search_knowledge` | `query: str (3–500)` | read | Runs §3 retrieval; returns sources with codes |
| `lookup_product` | `sku: str` pattern, or `query: str` | read | Exact SKU match, or name ILIKE search, top 5 |
| `get_order_status` | `order_number: str` pattern `^ORD-\d{4}$` | read | Order, lines, delivered vs ordered, promised date |
| `create_support_ticket` | `title, description, category (enum), priority (enum), order_number?` | write, approval | Proposal → approval → idempotent insert |

The LLM never sees SQL or table names. Tools call repository functions that take `org_id` from the injected context.

## 5. Integration architecture

- **LLM:** `infrastructure/llm/factory.py` builds a LangChain chat model for `LLM_PROVIDER ∈ {groq, ollama, fake}`. It is wrapped by `GuardedModel`, which checks the circuit breaker and the daily counter before each call, records an `llm_calls` row after it, and rotates to the next model in `LLM_FALLBACK_MODELS` on a 429. Paid providers don't exist in code.
- **Embeddings:** `infrastructure/embeddings` loads fastembed once per process (module-level, lazy) from bundled files.
- **Storage:** `infrastructure/storage` provides `put(doc_id, bytes)`, `get(doc_id)` and `delete(doc_id)`, with a Postgres backend.
- **Business systems:** products, orders and tickets are simulated tables behind repository interfaces, so a real OMS adapter could replace them later without touching tools.

## 6. Streaming path

`POST /conversations/{id}/messages` → FastAPI `StreamingResponse` over an async generator → `graph.astream(..., stream_mode=["messages", "custom"])`. Token chunks become `token` events and custom writes from nodes become `step`, `approval_required` and the other events. On Vercel, Services streams the function response straight through. In the fallback, Next.js rewrites proxy the stream (120 s cap, enforced by `RUN_TIMEOUT_S`). The browser consumes it with `fetch` plus a `ReadableStream` SSE parser, not `EventSource`, because the endpoint is a POST.

## 7. Deployment architecture

```mermaid
flowchart TB
  subgraph Vercel[Vercel Hobby project: helix-ai]
    NX[Next.js service: root]:::svc
    PY[FastAPI service: api/]:::svc
  end
  CF[Cloudflare DNS, when the domain exists] -.CNAME.-> Vercel
  Vercel --> NE[(Neon Free: main branch)]
  PY --> GQ[Groq]
  GHA[GitHub Actions] -->|migrate, then deploy| Vercel
  GHA -->|cron| NE
  classDef svc fill:#fff,stroke:#16191c
```

Fallback: the FastAPI Docker image on Render Free with `API_ORIGIN` set; Next.js rewrites `/api/*` to it. Details are in [DEPLOYMENT.md](DEPLOYMENT.md).

## 8. Security boundaries

```mermaid
flowchart LR
  U((Untrusted:<br/>browser input, uploaded files,<br/>retrieved document text,<br/>LLM output)) --> B1[Boundary 1: FastAPI validation<br/>Pydantic extra=forbid, size caps, CSRF, session]
  B1 --> B2[Boundary 2: authorization<br/>role deps + org-scoped repositories]
  B2 --> B3[Boundary 3: tool gate<br/>allowlist, arg schema, injected context, approval for writes]
  B3 --> D[(Postgres)]
```

LLM output is treated exactly like user input: it can request a tool but never chooses org, user, SQL or permissions. Document text can't grant capabilities, because the tool gate ignores what the model claims.

## 9. Scalability considerations

| Concern | MVP | Scale-up path |
|---|---|---|
| Inference | Free Groq quotas, about 100–150 turns/day | A paid provider behind the same factory (needs an explicit decision) |
| Ingestion | In-request, ≤ 4 MB | Blob client uploads plus a queue worker |
| Vector search | HNSW, < 50k chunks | Partition by org, hybrid search, reranker |
| Rate limits | Postgres fixed windows | Redis or Upstash |
| Tenancy | App-level scoping | RLS as defence in depth |
| Observability | DB tables and Vercel logs | OpenTelemetry export, LangSmith or Langfuse |
