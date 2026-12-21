# HELIX AI — Application Flows

Frontend routes are in `src/app`. Backend steps refer to [API.md](API.md) and [ARCHITECTURE.md](ARCHITECTURE.md).

## 1. Authentication

**Journey.** A visitor opens `/`. Signed out, they are redirected to `/login`, which offers "Try the demo as Support agent" and "…as Admin" plus a sign-in form. Sign-in leads to `/chat`. A new user registers at `/register`, which creates their own org with them as admin, and lands on `/knowledge` with an empty state that prompts an upload.

```mermaid
sequenceDiagram
  actor U as User
  participant W as Next.js
  participant A as FastAPI
  participant D as Postgres
  U->>W: GET /chat
  W->>A: GET /api/v1/auth/me (cookie)
  A-->>W: 401
  W-->>U: redirect /login?next=/chat
  U->>W: submit email + password (or demo button)
  W->>A: POST /auth/login | /auth/demo
  A->>D: rate-limit counter, user lookup, argon2 verify
  A->>D: INSERT sessions (token hash, csrf)
  A-->>W: 200 + Set-Cookie helix_session (HttpOnly), helix_csrf
  W-->>U: redirect next (/chat)
```

`src/middleware.ts` only checks that the cookie *exists*, for a fast redirect. Real authorisation is enforced by every API call. Sign-out sends POST `/auth/logout`, which deletes the row, clears the cookies and returns the user to `/login`.

## 2. Navigation map

```mermaid
flowchart LR
  login[/login/] --> chat
  register[/register/] --> knowledge
  subgraph App[Authenticated shell: NavRail + TopBar]
    dashboard[/dashboard/] --> runs
    chat[/chat/] -->|"View permit"| runDetail[/agent-runs/id/]
    chat -->|citation code| citation[[CitationViewer sheet]]
    runs[/agent-runs/] --> runDetail
    runDetail -->|DOC code| docDetail[/knowledge/id/]
    knowledge[/knowledge/] --> docDetail
    evaluations[/evaluations/]:::admin
    settings[/settings/]
  end
  classDef admin stroke-dasharray: 4 3
```

Employees don't see Evaluations, the upload control, or AI settings. Their direct URL access gets a 403 page with a "Back to Chat" link.

## 3. Document upload and ingestion

**Journey (admin).** On `/knowledge`, the admin drops a PDF. The client checks type and size (≤ 4 MB). The row appears as PENDING, then PROCESSING with the page count, then READY with the chunk count. On failure it shows FAILED, the reason, and a Retry button.

```mermaid
sequenceDiagram
  actor Ad as Admin
  participant W as Next.js
  participant A as FastAPI
  participant D as Postgres
  Ad->>W: drop file
  W->>W: client check: .pdf/.txt, ≤4 MB
  W->>A: POST /documents (multipart, X-CSRF-Token)
  A->>A: magic bytes, size, sha256
  A->>D: duplicate checksum in org? → 409
  A->>D: INSERT documents PENDING + document_files
  A->>D: UPDATE PROCESSING (commit, visible to others)
  A->>A: extract pages → normalise → chunk → embed (batched)
  alt success
    A->>D: INSERT chunks, UPDATE READY, chunk_count
    A-->>W: 201 READY
  else failure (encrypted, no text, OOM, timeout)
    A->>D: UPDATE FAILED, error_message, attempts+1
    A-->>W: 201 FAILED + reason
  end
  W-->>Ad: row updates; toast on finish
```

Delete is admin-only and goes through an AlertDialog confirmation. Seeded demo documents show a lock and "Demo document". Retry goes POST `/documents/{id}/retry` and repeats the same pipeline.

## 4. RAG question answering (via the agent)

**Journey.** The agent types "Can a customer return opened boxes of floor tiles?". The permit panel shows work item #1 `search_knowledge`, which turns green after about 300 ms. Tokens stream in with inline codes `DOC-02 p.4`. The status line announces "Answer ready, 2 sources".

```mermaid
sequenceDiagram
  participant W as Chat UI
  participant A as FastAPI
  participant G as LangGraph
  participant L as Groq
  participant D as pgvector
  W->>A: POST /conversations/{id}/messages {content}
  A-->>W: event run {RUN-0193}
  A->>G: astream(state)
  G->>L: agent node (tools bound)
  L-->>G: tool_call search_knowledge{query}
  G-->>W: event step #1 PENDING
  G->>D: embed query, top-5 org-scoped
  D-->>G: chunks + scores
  G-->>W: event step_result #1 SUCCEEDED (3 sources, 41 ms)
  G->>L: agent node with tool result
  L-->>G: answer tokens with codes
  G-->>W: event token…
  G->>G: finalize: validate citations
  G-->>W: event citation ×n, usage, done
```

If the best score is below the threshold, the tool returns `insufficient_context`. The model answers "I couldn't find this in the knowledge base", and the UI shows the *Not in the knowledge base* notice with no citations.

## 5. Agent execution with tool calling

"Was ORD-1042 delivered in full? If not, open a ticket."

```mermaid
flowchart TD
  S[User message] --> AG[agent node]
  AG -->|get_order_status ORD-1042| T1[tools node: validate → authorize → run ≤10s → persist]
  T1 -->|PARTIALLY_DELIVERED, 12 of 40 bags| AG
  AG -->|create_support_ticket …| GATE{write tool?}
  GATE -->|yes| AP[approval node: persist AWAITING_APPROVAL, interrupt]
  AP --> STOP[stream ends: done AWAITING_APPROVAL]
  GATE -->|no| AG
  AG -->|no more calls| FIN[finalize]
```

Malformed arguments (for example `order_number: "1042"`) fail Pydantic. The tool result tells the model the expected format, the work item shows FAILED with the validation message, and the model may retry within the iteration budget.

## 6. Human approval

```mermaid
sequenceDiagram
  actor U as Support agent
  participant W as Permit panel
  participant A as FastAPI
  participant G as LangGraph (checkpointer)
  participant D as Postgres
  G-->>W: event approval_required {step 3, ticket draft}
  W-->>U: ApprovalGate (yellow band), focus moves to heading
  alt Approve
    U->>W: Approve (+ optional note)
    W->>A: POST /agent/runs/{id}/approve {tool_call_id}
    A->>D: lock tool_call row; already decided → 409 with existing ticket
    A->>G: resume Command(approve) on thread_id
    G->>D: INSERT ticket ON CONFLICT idempotency_key DO NOTHING
    G-->>W: step_result SUCCEEDED (TCK-0032), tokens, done COMPLETED
  else Reject
    U->>W: Reject (+ reason)
    W->>A: POST /reject
    A->>G: resume Command(reject)
    G-->>W: tokens ("Ticket not created…"), done REJECTED
  end
```

Pending approvals also appear on `/dashboard` and as the Agent runs badge. An admin can decide any approval in the org from `/agent-runs/[id]`. Runs left awaiting for more than 7 days become CANCELLED.

## 7. Agent execution history

`/agent-runs` is a table of code, status sign, request, tools used, tokens, latency and started time, with filters for status and mine/all (admin). `/agent-runs/[id]` is the full permit:

1. Request: user, time, conversation link
2. Work items: each step's tool, sign, args (mono JSON), result (collapsible), ms, status, and error
3. Sign-off: the approval decision, who decided, when, and the note
4. Result: the final answer with citations, plus the reasoning summary (derived from steps)
5. Usage: LLM calls (provider, model, tokens, latency) and the budget strip

## 8. Evaluation workflow

```mermaid
flowchart LR
  DS[evals/datasets/*.jsonl<br/>versioned] --> CLI[scripts/run_eval.py --suite retrieval|answer|agent]
  UI[/evaluations: Run retrieval suite/] --> API[POST /evaluations]
  API --> RS[retrieval suite: no LLM]
  CLI --> RS
  CLI --> AS[answer + agent suites: Groq or Ollama, quota-aware]
  RS --> DB[(evaluation_runs / results)]
  AS --> DB
  DB --> DASH[/evaluations: scoreboard, delta vs baseline, per-case table/]
```

An admin marks a run as baseline. Every later run shows its delta per metric. Failed cases link to their details: retrieved vs expected chunks, the answer, the tool chosen vs expected, and the judge rationale.

## 9. Error and recovery flows

| Failure | Detection | User sees | Recovery |
|---|---|---|---|
| Session expired | 401 from any call | Redirect to `/login?next=…` | Sign in again; draft message kept in sessionStorage |
| CSRF mismatch | 403 `csrf_failed` | "Your session changed, reload" | Reload fetches a fresh cookie |
| Upload invalid | 400/413/409 | Inline error on the uploader row | Fix the file; duplicates link to the existing document |
| Ingestion failed | status FAILED | Reason and Retry | `/retry`; PROCESSING older than 10 min is reaped to FAILED |
| Tool timeout or error | tool_call FAILED / TIMED_OUT | Red circle-slash on the work item; the model explains | The model may retry within budget; the run continues |
| Budget hit | iterations or tokens ≥ cap | "Stopped: step budget reached" | The user rephrases; the trace shows where it stopped |
| Provider 429 or quota | circuit open | Next model tried silently; all open → ReplayBanner | Replay recorded runs; live resumes after `Retry-After` or the next day |
| SSE dropped | fetch stream error | "Connection lost, run continues" | The UI polls `GET /agent/runs/{id}` until terminal and renders the result |
| DB cold start | slow first query | "Waking the database…" after 1.5 s | Automatic; Neon resumes in under 1 s |
| Unknown 500 | problem+json with request_id | Inline error with request ID | Retry; the request ID finds the log line |
