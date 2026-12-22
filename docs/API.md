# HELIX AI — API Design

FastAPI serves an OpenAPI 3.1 schema at `/api/v1/openapi.json`, and Swagger UI at `/api/docs` in development only. This document records the contract decisions; the generated schema is the field-level reference.

## 1. Conventions

| Topic | Rule |
|---|---|
| Base path | `/api/v1`. The browser calls the same origin; Next.js rewrites `/api/*` to the backend (ADR-0005) |
| Format | JSON, `snake_case` fields, UUIDs as strings, timestamps ISO-8601 UTC |
| Auth | Session cookie `helix_session` (HttpOnly, Secure, SameSite=Lax, Path=/). Every endpoint needs it unless marked **public** |
| CSRF | Unsafe methods need header `X-CSRF-Token` equal to the session's CSRF token, which is sent in the readable cookie `helix_csrf` (double-submit, bound to the session). Mismatch → 403 `csrf_failed` |
| Roles | `ADMIN`, `EMPLOYEE`. Endpoints marked **admin** return 403 to employees |
| Tenancy | Org comes from the session only. Another org's resource → **404**, never 403 |
| IDs in UI | Human codes are derived, never accepted as identifiers: `RUN-0192`, `TCK-0031`, `DOC-04` |
| Request ID | `X-Request-ID` is accepted if it is a valid UUID, otherwise generated. It is echoed on every response and log line |
| Versioning | Breaking change → `/api/v2`. Additive fields are allowed within v1 |

### Pagination
Cursor-based for lists that grow (documents, conversations, runs, evaluations, tickets):
`GET /documents?limit=20&cursor=<opaque>` → `{ "items": [...], "next_cursor": "..." | null }`. `limit` 1–100, default 20. The cursor encodes `(sort_key, id)`.

### Errors (RFC 9457 problem details)
```json
{ "type": "about:blank", "title": "Validation failed", "status": 422,
  "code": "validation_error", "detail": "file: must be PDF or TXT",
  "request_id": "6f1c…", "errors": [{ "loc": ["file"], "msg": "…" }] }
```
| Status | `code` examples |
|---|---|
| 400 | `bad_request`, `unsupported_file`, `empty_document` |
| 401 | `not_authenticated`, `session_expired` |
| 403 | `forbidden`, `csrf_failed`, `demo_restricted` |
| 404 | `not_found` |
| 409 | `duplicate_document`, `already_decided`, `run_not_awaiting_approval` |
| 413 | `file_too_large` |
| 422 | `validation_error` |
| 429 | `rate_limited`, `quota_exceeded` (+ `Retry-After`) |
| 503 | `provider_unavailable`, `provider_quota_exhausted` |

### Validation and limits
Pydantic v2 models with `extra="forbid"` on every request body. Limits are configurable via env:

| Limit | Default |
|---|---|
| Upload size | `MAX_UPLOAD_MB=4` (Vercel caps function request bodies at 4.5 MB, ADR-0008) |
| PDF pages | `MAX_PDF_PAGES=200` |
| Ingested text | 2 000 000 characters and 600 chunks per document; 2 MB of content stream per PDF page. Over the limit → FAILED with a user-safe message. Keeps in-request ingestion inside the 120 s proxy timeout |
| Message length | 4 000 chars |
| Docs per org (demo) | 50 |
| Requests per user per minute | 30 general, 6 chat/agent |
| Agent runs per user per day | `QUOTA_RUNS_PER_DAY=50` (demo: 20) |
| Tokens per run | `AGENT_MAX_TOKENS_PER_RUN=12000` |
| Sign-in attempts | 5 per 15 min per email (every attempt counts; behind the same-origin rewrite the client IP is not trustworthy) |
| Demo sign-in | 60 per minute, global |

Rate limits and quotas are fixed-window counters in Postgres (`usage_counters`), because serverless instances share no memory (ADR-0002). Responses carry `RateLimit-Limit`, `RateLimit-Remaining` and `RateLimit-Reset`.

## 2. Endpoints

### Health — public
| Method | Path | Response |
|---|---|---|
| GET | `/health` | `{status:"ok"}`: liveness, no DB |
| GET | `/health/ready` | `{status, db, migrations, provider}`: 503 if DB is unreachable |

### Auth
| Method | Path | Notes |
|---|---|---|
| POST | `/auth/register` | **public**. `{email, password (≥12 chars), full_name, organization_name}` creates a new org with the user as ADMIN → 201 + session cookies. Can be disabled with `REGISTRATION_ENABLED=false` |
| POST | `/auth/login` | **public**. `{email, password}` → 200 `{user, organization}` (same shape as `/auth/me`) + cookies. Same error for unknown email and wrong password |
| POST | `/auth/demo` | **public**. `{role:"EMPLOYEE"\|"ADMIN"}` → signs in to the seeded demo org (seeded on first use if missing). Only when `DEMO_MODE=true`, otherwise 404. Registration refuses the reserved demo domain `bricklore.example` |
| POST | `/auth/logout` | Deletes the session row and clears cookies → 204 |
| GET | `/auth/me` | `{user:{id,email,full_name,role,is_demo}, organization:{id,name,is_demo}}` |

Deviation from HelixAI.md: there is no `/auth/refresh`. Server-side sessions slide on use, so there are no access tokens to refresh (ADR-0003).

### Documents
| Method | Path | Notes |
|---|---|---|
| POST | `/documents` | **admin**. `multipart/form-data` field `file`. Stores the file, then ingests inside the request (ADR-0008) → 201 `{id, code, filename, status:"READY"\|"FAILED", chunk_count, error_message}`. While it runs, other viewers see PROCESSING. 409 when the same checksum already exists in the org. Demo users get 403 `demo_restricted`: the shared demo knowledge base is read-only |
| GET | `/documents` | `?status=&q=&cursor=&limit=` → items `{id, code, filename, mime_type, size_bytes, status, page_count, chunk_count, error_message, created_at}` |
| GET | `/documents/{id}` | The above plus `created_by`, `attempts` |
| GET | `/documents/{id}/chunks` | `?page=` → `[{id, chunk_index, page_number, content, token_count}]` (powers `/knowledge/[id]` and the citation viewer) |
| GET | `/documents/{id}/file` | Streams the original (`Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`) |
| POST | `/documents/{id}/retry` | **admin**. Only from FAILED; re-runs ingestion in the request → 200 with the new status |
| DELETE | `/documents/{id}` | **admin**. 403 `demo_restricted` for seeded documents in the demo org → 204 |

### Conversations and chat (agent-backed)
Every chat message is handled by the agent. The agent decides whether to call `search_knowledge` (RAG), other tools, or none. One pipeline means one trace format (ADR-0006).

| Method | Path | Notes |
|---|---|---|
| POST | `/conversations` | `{title?}` → 201 |
| GET | `/conversations` | `{items, next_cursor}`: own conversations only, most recently active first |
| GET | `/conversations/{id}` | `{id, title, created_at, updated_at}` |
| DELETE | `/conversations/{id}` | → 204 |
| GET | `/conversations/{id}/messages` | `[{id, role, content, citations[], agent_run_id, created_at}]` |
| POST | `/conversations/{id}/messages` | `{content}` (1–4000 chars after trimming) → **`text/event-stream`** (below). Creates the user message and an agent run (`RUN-nnnn`). 6 per user per minute and `QUOTA_RUNS_PER_DAY` runs per user per day (demo `DEMO_QUOTA_RUNS_PER_DAY`) → 429 `rate_limited`. Every free model open on the circuit breaker → 429 `quota_exceeded` before any message or run is stored. Demo visitors share one demo user, so their chats, runs and chat limits are scoped to their own session |

### SSE stream format
`Content-Type: text/event-stream`, `Cache-Control: no-cache, no-transform` (`no-transform` stops the Next.js proxy from gzip-buffering the stream), `X-Accel-Buffering: no`. A heartbeat comment `: ping` is sent every 15 s. Each event carries `id:` (sequence) and one JSON `data:` line.

| event | data | When |
|---|---|---|
| `replay` | `{recorded_at}` | First, on a showcase replay only |
| `run` | `{run_id, code:"RUN-0192", status:"RUNNING"}` | First (second on a replay) |
| `status` | `{phase:"thinking"\|"retrieving"\|"calling_tool"\|"generating"}` | Phase changes |
| `step` | `{tool_call_id, step, tool, arguments, status:"PENDING"}` | Tool call starts |
| `step_result` | `{tool_call_id, step, status, result_preview, latency_ms}` | Tool call ends |
| `approval_required` | `{tool_call_id, step, tool, arguments, summary}` | Graph interrupted; the stream then ends with `done{status:"AWAITING_APPROVAL"}` |
| `token` | `{content}` | Answer tokens |
| `citation` | `{code:"DOC-04 p.3", chunk_id, document_id, page, filename, score}` | Validated citation |
| `usage` | `{input_tokens, output_tokens, iterations, budget:{max_tokens, max_iterations}}` | Before `done` |
| `done` | `{run_id, status, message_id}` | Last |
| `error` | problem-details object | Terminal error; the run is marked FAILED |

A client that disconnects doesn't cancel the run: the run finishes server-side and the trace is still persisted.

Notes (M4): `token` events stream the model's raw text. Citations are validated when the run finishes, so the stored assistant message (fetch it by `done.message_id`) is authoritative and may differ from the streamed text when an invalid marker was dropped. A run stopped by `AGENT_MAX_ITERATIONS`, the token budget or provider quota still ends with `usage` and `done{status:"FAILED"}` and an explanatory assistant message, and `agent_runs.error_code` is `iteration_limit`, `token_budget` or `quota_exceeded`. `error` is reserved for a run timeout or an internal failure. A tool name outside the allowlist yields `step`/`step_result` with status FAILED but is never stored in `tool_calls`, because the database allowlist refuses it.

### Agent runs and approvals
| Method | Path | Notes |
|---|---|---|
| GET | `/agent/runs` | `?status=&mine=true&cursor=` → `[{id, code, status, input, tool_count, input_tokens, output_tokens, latency_ms, started_at, requires_approval}]`. Employees see their own; admins see the org |
| GET | `/agent/runs/{id}` | The run plus its full trace: `tool_calls[]` (args, result, status, timings, approval fields), `llm_calls[]` (provider, model, tokens, latency), `reasoning_summary`, `messages[]` |
| POST | `/agent/runs/{id}/approve` | `{tool_call_id, note? ≤ 500}` (unknown keys → 422). Allowed for the run's requester or an admin in its org; anyone else gets 404. Records the decision under row locks, then resumes the graph → **SSE** (first `run`, then the same events). 409 `already_decided` on a repeat or a concurrent second click, with `{"decision": <tool call status>, "ticket": <ticket or null>}` (`ticket` is null after a rejection, or while the first approval is still creating it) |
| POST | `/agent/runs/{id}/reject` | `{tool_call_id, note?}` → resumes with a rejection; no LLM call; the run ends REJECTED with the message "Ticket not created: the request was rejected." → SSE |
| POST | `/agent/runs/{id}/cancel` | Only when AWAITING_APPROVAL → 200 `{id, status:"CANCELLED"}`; the pending call becomes REJECTED (note "cancelled"). Otherwise 409 `not_awaiting_approval` |
| GET | `/approvals` | `?status=pending` (the only value) → `{items:[{tool_call_id, run_id, run_code, tool, arguments, created_at}]}`: pending approvals in runs visible to the caller, newest first, at most 100 |

Notes (M5): a `create_support_ticket` call is validated and preflighted (a named order must exist in the org) and stored AWAITING_APPROVAL with `idempotency_key = sha256(run_id:args)`. The stream then emits `step` (PENDING), `approval_required{…, summary:'HIGH DAMAGED ticket "…" for ORD-1042'}`, `usage` and `done{status:"AWAITING_APPROVAL", message_id:null}`. The paused graph is checkpointed in Postgres, so any process can resume it. After approval the ticket is inserted `ON CONFLICT (organization_id, idempotency_key) DO NOTHING`, and `step_result` reports `TCK-0001 created`. The graph executes the write only if the stored row says APPROVED. A model that asks for two writes in one turn gets "one write per turn" for the second. Approvals left waiting over 7 days become CANCELLED.

Deviation from HelixAI.md: `POST /agent/run` is folded into the messages endpoint, and `/agent/runs/{id}/trace` into the run detail (ADR-0006).

### Showcase replay (quota fallback, ADR-0009)
| Method | Path | Notes |
|---|---|---|
| GET | `/showcase/runs` | **public** when `DEMO_MODE=true`, else 404. Up to 10 recorded real runs from the demo org (`agent_runs.is_showcase`), newest first: `{items:[{id, code, input, recorded_at, tools}]}` |
| GET | `/showcase/runs/{id}/stream` | Re-emits the persisted run as the same SSE events, paced at the recorded timings (tool latency capped at 1.5 s, 20 ms per word), with an extra first event `replay {recorded_at}`. Makes no LLM call and never emits `approval_required`: the recorded decision shows as the step's status. 404 for a run that is not a demo-org showcase run |

When the live quota is exhausted, `POST /conversations/{id}/messages` returns 429 `quota_exceeded` with `{"replay_available": <bool>}`. The flag is true only when a showcase run exists; showcase runs are recorded with `uv run python -m app.cli.record_showcase` (the three chat suggestions, the ticket write approved).

### Tickets
| Method | Path | Notes |
|---|---|---|
| GET | `/tickets` | `?status=&cursor=` → `[{id, code, title, category, priority, status, order_number, created_at, agent_run_id}]` |
| GET | `/tickets/{id}` | Full ticket |

Tickets are created **only** by an approved `create_support_ticket` tool call. There is no direct POST. Items: `{id, code:"TCK-0001", title, description, category, priority, status, order_number, agent_run_id, created_at}`; `{items, next_cursor}`, newest first. Org members read the org's tickets; demo visitors see only tickets from their own session's runs. A foreign-org ID → 404.

### Evaluations — admin
| Method | Path | Notes |
|---|---|---|
| POST | `/evaluations` | `{dataset:"helix-core", config_overrides?:{chunk_size? 64–1000, overlap? ≤ chunk_size/2, top_k? 1–20, threshold? 0–1}}` → 201 with the finished run (`status:"COMPLETED"`, `config`, `summary`). Synchronous: the retrieval suite runs in seconds (ADR-0008). One running eval per org (409 `evaluation_running`); a run stuck in RUNNING for 10 min is marked FAILED. Unknown keys → 422 |
| GET | `/evaluations` | `{items, next_cursor}`, newest first, with summary metrics |
| GET | `/evaluations/{id}` | Run plus `results[]` (per case) and `baseline_delta` (`{baseline_id, <metric>: run − baseline}`, `null` without a baseline) |
| POST | `/evaluations/{id}/baseline` | Marks the run as the baseline for its dataset (unmarks the previous one). 409 `not_completed` unless COMPLETED. Demo users get 403 `demo_restricted`: the demo baseline is seeded at startup at the configured defaults |

### Dashboard and settings
| Method | Path | Notes |
|---|---|---|
| GET | `/metrics/overview` | `?range=24h\|7d\|30d` → `{runs, success_rate, p50_latency_ms, p95_latency_ms, tokens_in, tokens_out, pending_approvals, documents_ready, latest_eval, series:[{bucket, runs, errors, tokens}]}`. Employees see their own; admins see the org |
| PATCH | `/me` | `{full_name}` (demo users: 403) |
| POST | `/me/password` | `{current_password, new_password}` → revokes the user's other sessions |
| GET | `/quota` | `{runs_used, runs_limit, live, replay_available}`: the caller's runs today against their daily cap (demo visitors per session), `live` false when the cap is spent or every model's circuit is open (M8; powers the quota meter and the replay banner) |
| GET | `/settings/ai` | **admin**. `{active_provider, providers:[{name, configured, healthy, circuit:"closed"\|"open", quota_state}], embedding_model, embedding_dim, retrieval:{top_k, threshold, chunk_size, overlap}, limits}`. Never returns keys |
| PATCH | `/settings/ai` | **admin**. `{active_provider?, top_k?, threshold?}`; only configured free providers are accepted . Not built in M8: settings stay in environment variables |

## 3. Security headers
The backend sends `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` and `Cache-Control: no-store` on authenticated JSON. The frontend sets the CSP (`default-src 'self'`; `connect-src 'self'`), `frame-ancestors 'none'` and HSTS (in production). CORS: same-origin through the rewrite, so the API allows only `ALLOWED_ORIGINS` (empty by default). Credentials are never allowed with a wildcard.
