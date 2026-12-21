# Architecture Decision Records

Format: context → decision → consequences. Status is Accepted unless noted.

## ADR-0001 Modular monolith, root Next.js + `api/`
**Context.** A 14-day build by one person, with the frontend and backend in different languages. The author's preferred repo layout puts Next.js at the root.
**Decision.** One repo with two deployables: the Next.js app at the root (`src/`) and FastAPI in `api/`. FastAPI is split into modules (`auth, documents, ingestion, rag, agent, tools, conversations, evaluations, metrics, showcase`) that talk only through service functions, never through each other's tables. No microservices, queues or Storybook.
**Consequences.** Simple to run and deploy. Module boundaries are enforced by convention and review, not by the network.

## ADR-0002 Hosting: Vercel Hobby with Services (Beta) as primary, Render Free as fallback
**Context.** The budget is $0 with no card. Hugging Face Docker Spaces need PRO. Koyeb and Fly need a card. Cloud Run needs a billing account. Cloudflare Python Workers get 10 ms of CPU. See FREE_TIER_RESEARCH.md.
**Decision.** Deploy Next.js and FastAPI as one Vercel project (Services, Beta), routed by `vercel.json`, with Neon Free for Postgres and pgvector. Fallback: Next.js on Vercel and FastAPI in Docker on Render Free behind a Next.js rewrite. The author confirmed this on 2026-12-21.
**Consequences.** One origin and no sleep. The code must be serverless-safe: no in-memory state, no work after the response, Postgres-backed rate limits, and ≤ 300 s per request. Risks: the Beta may change, and going over the Hobby allowance pauses the whole project. Both are documented and watched.

## ADR-0003 Server-side sessions instead of JWT access and refresh tokens
**Decision.** An opaque random cookie, its hash stored in `sessions`, with a CSRF token bound to the row.
**Consequences.** Instant revocation (sign-out, password change) and no refresh endpoint. Each request costs one indexed lookup, which is negligible at this scale.

## ADR-0004 Tenant isolation in the application layer, not Postgres RLS
**Decision.** Repositories require `org_id`; a foreign ID returns 404; a cross-tenant test suite runs in CI. RLS is deferred.
**Consequences.** Simpler pooling on Neon. The risk of a missed filter is mitigated by the test suite and by having no unscoped query helpers.

## ADR-0005 A single public origin
**Decision.** The browser only ever talks to the site origin. `/api/*` is routed to FastAPI by `vercel.json` (primary) or a Next.js rewrite (fallback). CORS stays closed.
**Consequences.** Cookies are first-party with SameSite=Lax, and SSE needs no CORS setup. The custom domain needs one DNS record (apex or `www`) and no `api.` subdomain. The `API_DOMAIN` placeholder stays unused unless the fallback is used without a rewrite.

## ADR-0006 Chat is always agent-backed
**Decision.** Every chat message starts an agent run. RAG is the `search_knowledge` tool, and citations come from that tool's results. `POST /agent/run` and `/trace` from HelixAI.md are merged into the messages and run-detail endpoints.
**Consequences.** One pipeline, one trace format, and every answer is inspectable. Pure RAG is still callable directly by the eval harness, so retrieval can be measured without the agent.

## ADR-0007 In-process embeddings: fastembed `bge-small-en-v1.5` (384-d)
**Decision.** Embed in FastAPI on CPU and bundle the model files in the build.
**Consequences.** No embedding quota, no data leaving the app, and identical dev and prod. Quality is lower than large hosted models, which the eval measures. The 512-token window is in tension with the requested 700-token chunks; the eval decides between them (TECHNICAL_REQUIREMENTS §9).

## ADR-0008 Files in Postgres, ingestion in the request, 4 MB upload cap
**Context.** Vercel caps function request bodies at 4.5 MB, and functions may freeze after responding.
**Decision.** Store the original bytes in `document_files`, run ingestion synchronously in the upload or retry request, and cap uploads at 4 MB. No Blob, R2 or queue.
**Consequences.** One provider fewer and one code path everywhere. Ingestion must finish inside the request: it is capped at 2 M characters and 600 chunks per document (about 60 s of embedding), and the Next.js rewrite proxy timeout is raised to 120 s. Larger files and true background jobs are future work. Moving to Vercel Blob client uploads needs one new storage backend.

## ADR-0009 Free LLM via Groq; at the quota limit, cap and replay
**Context.** The verified free limits are about 100 requests/day per model (UNVERIFIED by plan; check in the Groq console), roughly 100–150 agent turns/day. Gemini's free tier trains on inputs and is not allowed for EEA/UK users.
**Decision.** Groq models with same-provider rotation, a circuit breaker, per-visitor and global daily caps, and no paid provider in code. When the quota runs out, the UI shows a clear banner and offers **replay of recorded real runs** (`is_showcase`). Those runs are recorded with `scripts/record_showcase.py` against a real model, and they are labelled "Recorded run" everywhere. Ollama is the local fallback; a deterministic `fake` model serves tests. The author confirmed this on 2026-12-21.
**Consequences.** The public demo always shows something truthful. Live capacity is small and stated in the README.
