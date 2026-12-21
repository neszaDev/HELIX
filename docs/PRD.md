# HELIX AI — Product Requirements Document

Status: v1.1 (supersedes §1 of `HelixAI.md`, which stays the source spec) · Owner: project author · Updated: 2026-12-21

> **Confirmed** = stated by the author in `HelixAI.md`, the master execution prompt or the discovery interview. **Assumption** = decided by the build agent, recorded here for review.

## 1. Product overview

HELIX AI is an enterprise knowledge and operations agent for customer-support teams. A support agent asks a question in plain language. HELIX answers from the company's own documents, with citations that link to the exact page. It also carries out a small set of business operations through tools: product lookup, order status and support-ticket creation. Every tool call is traced and visible. Every write waits for a human to approve it.

The demo company is a **fictional construction-materials retailer** (ISIC/TSIC section G, retail sale of other construction materials). Its products include cement, aggregates, tiles, roofing, pipes, fasteners, sealants and tools. All business data is simulated. (Confirmed.)

## 2. Vision and objectives

**Vision:** an AI assistant that a support team can trust, because it shows its sources, shows its work, and never writes without permission.

**Portfolio objective (confirmed):** within the first minute, show a technical evaluator nine engineering skills: ingestion, vector retrieval, grounded RAG with citations, stateful agents, controlled tool execution, human approval, evaluation, observability, and zero-cost deployment.

**Lead proof (confirmed):** agent transparency. The live run trace and the approval gate are the centrepiece of the UI.

## 3. Problem statement

Support agents at a building-materials retailer answer the same kinds of question all day: return rules for opened tile boxes, delivery terms for site drops, which sealant suits exterior roofing, whether order ORD-1042 arrived in full. The answers are spread across policy PDFs, spec sheets, the product catalog and the order system. Agents switch between tools, copy facts by hand, and sometimes quote outdated policy.

Generic chatbots don't fix this. They can't cite company documents, they hallucinate policy, and they either can't act or act without control. HELIX combines grounded answers with tool execution that is permission-checked, audited and approved by a human.

## 4. Personas

| Persona | Who | Goal | Pain today |
|---|---|---|---|
| **Admin** (confirmed role) | Support team lead / knowledge owner | Keep the knowledge base current; trust the AI's quality; control usage | Can't measure whether the AI is right; uploads disappear into a black box |
| **Employee** (confirmed role) | Support agent at the trade counter or on the phone | Answer correctly and quickly; raise tickets for damaged or late deliveries | Hunts across PDFs and systems; fears quoting the wrong policy |
| **AI assistant user** | Any signed-in user talking to the agent | Get a cited answer or a completed action in one conversation | Doesn't know why the AI said what it said |
| **Evaluator** (portfolio audience, confirmed) | Recruiter, AI hiring manager, engineer | Judge engineering depth in minutes, without setup | Most AI demos are API wrappers that hide their internals |

## 5. User stories

IDs are referenced by acceptance criteria (§9) and tests.

### Admin
- **A1** As an admin, I upload PDF and TXT policy documents so the assistant can answer from them.
- **A2** As an admin, I see each document's ingestion status (Pending, Processing, Ready, Failed), chunk count and error, so I know what is searchable.
- **A3** As an admin, I retry a failed ingestion without uploading the file again.
- **A4** As an admin, I delete a document, and its chunks stop appearing in answers immediately.
- **A5** As an admin, I run the evaluation suite and compare the result with the baseline.
- **A6** As an admin, I see usage figures (runs, tokens, latency, errors, quota state) for my organisation.
- **A7** As an admin, I approve or reject pending write actions raised by any agent in my organisation.

### Employee
- **E1** As an employee, I register or sign in and see only my organisation's data.
- **E2** As an employee, I ask a policy question and get a streamed answer with citations (document and page).
- **E3** As an employee, I open a citation and see the exact passage that was retrieved.
- **E4** As an employee, I am told plainly when the knowledge base does not cover my question.
- **E5** As an employee, I browse documents and read their extracted pages (read-only).

### AI assistant user
- **U1** As a user, I ask "Was ORD-1042 delivered in full?" and the agent looks the order up and answers.
- **U2** As a user, I ask about a product (SKU, stock, unit, spec) and the agent looks it up.
- **U3** As a user, I ask the agent to raise a ticket. It shows the ticket it intends to create and waits for my approval.
- **U4** As a user, I watch the run live: each step, tool, arguments, result, duration and tokens.
- **U5** As a user, I open any past run and see its full trace, its approval decision and any errors.
- **U6** If a request repeats (double-click, retry), I get the same ticket, not a duplicate.

### Evaluator
- **V1** As an evaluator, I open the public demo and sign in to a safe demo account with one click.
- **V2** As an evaluator, I read the README and understand the architecture, trade-offs and eval results in five minutes.

## 6. Functional requirements

| ID | Requirement | Stories |
|---|---|---|
| F01 | Register, sign in, sign out; HttpOnly cookie session; CSRF protection; roles ADMIN and EMPLOYEE; every query scoped by organisation | E1, V1 |
| F02 | Upload PDF/TXT (max size configurable, default 10 MB); validate by magic bytes and extension; store the original; extract text per page; normalise; chunk (~700 tokens, ~100 overlap); embed; store in pgvector; track status; retry; delete; skip duplicate uploads by checksum | A1–A4 |
| F03 | RAG: validate question; embed; top-k vector search (k=5) filtered by organisation; similarity threshold; build context; generate grounded answer; validate that every cited chunk was retrieved; return an insufficient-context answer when retrieval is weak; stream over SSE | E2–E4 |
| F04 | LangGraph agent with an allowlist of four tools: `search_knowledge`, `lookup_product`, `get_order_status`, `create_support_ticket`. Pydantic-validated arguments; server-side authorisation; per-tool timeout; max iterations; LLM never runs SQL | U1–U3 |
| F05 | Human approval: `create_support_ticket` pauses the graph (interrupt) and persists the proposed arguments. Only the requester or an admin in the same organisation can approve or reject; approval resumes the run; idempotency key prevents duplicates | U3, U6, A7 |
| F06 | Execution history: persist runs and tool calls (args, result, status, timings, tokens, approval, error, reasoning summary); list and detail views | U4, U5 |
| F07 | Evaluation: versioned datasets; metrics for retrieval relevance, context precision, context recall, faithfulness, citation correctness, tool-selection accuracy and tool-execution success; persisted runs; baseline comparison; admin only | A5 |
| F08 | Observability: request ID on every request and log line; per-LLM-call provider, model, tokens, latency and error; structured JSON logs without secrets or document bodies | A6 |
| F09 | Cost protection: per-user request quota, token cap per run, provider quota detection with circuit breaker, no paid fallback, clear quota-exceeded message | A6 |
| F10 | Demo mode: seeded org, users, documents, products, orders, tickets and eval baseline. Demo accounts can't delete seeded documents or change other users. Writes are approval-gated and can be reset | V1 |

## 7. Non-functional requirements

| Area | Requirement |
|---|---|
| Cost | $0/month infrastructure and inference (confirmed). Free allowances only, no trials or credits |
| Performance | Time to first streamed token ≤ 3 s at p50 on a warm backend (free providers vary); vector search ≤ 200 ms for ≤ 50k chunks |
| Availability | Best effort on free tier. Cold starts are documented and shown in the UI ("waking the server") |
| Security | OWASP ASVS L1 baseline; Argon2id passwords; HttpOnly, Secure, SameSite cookies; CSRF token; rate-limited sign-in; tenant isolation tested |
| Privacy | No document content in logs. Provider data-use terms documented in FREE_TIER_RESEARCH.md |
| Accessibility | WCAG 2.2 AA; keyboard-operable chat, trace and approval; live regions for streaming |
| Portability | `docker compose up --build` runs the whole MVP offline with a local model fallback |
| Maintainability | Modular monolith; typed API contracts; tests in CI |

## 8. MVP scope

**In (must):** F01–F10, all routes in the master prompt (`/login`, `/register`, `/dashboard`, `/knowledge`, `/knowledge/[id]`, `/chat`, `/agent-runs`, `/agent-runs/[id]`, `/evaluations`, `/settings`), Docker Compose, CI, free-tier deployment, README.

**Should (if time allows, after the baseline eval):** hybrid search (pgvector + Postgres full-text, RRF), reranking, cost dashboard trends.

**Out of scope (confirmed):** multi-agent, fine-tuning, voice, real ERP integrations, billing, multi-region, Kubernetes, autonomous financial transactions, DOCX upload, SSO, per-document ACLs beyond organisation scope.

## 9. Acceptance criteria

| ID | Criterion | Verified by |
|---|---|---|
| AC1 | A user in org A can never read, retrieve, cite, approve or delete org B data (HTTP 404, never 403, to avoid leaking existence) | API security tests |
| AC2 | Valid PDF/TXT reach READY with ≥ 1 chunk; invalid type, empty, oversize or encrypted PDF are rejected with a clear error | Pytest + Playwright |
| AC3 | Every citation in an answer refers to a chunk retrieved for that answer; invented citation markers are stripped | RAG unit tests + eval citation metric |
| AC4 | An off-topic question returns the insufficient-context answer with no citations | Eval dataset negative cases |
| AC5 | "Check ORD-1042" produces a `get_order_status` call and a correct answer | Agent eval + E2E |
| AC6 | A ticket request pauses at AWAITING_APPROVAL; no ticket row exists before approval; approval creates exactly one ticket; a repeated approval returns the same ticket | Pytest + E2E |
| AC7 | Malformed tool arguments are rejected with the tool call marked FAILED; the run doesn't crash | Agent tool tests |
| AC8 | A run never exceeds `AGENT_MAX_ITERATIONS` or the per-run token cap | Agent tests |
| AC9 | Each run's trace shows steps, args, results, durations, tokens and approval status | E2E |
| AC10 | `make eval` (or the UI button) produces a persisted run with all seven metrics | Eval CI job |
| AC11 | Provider quota exhaustion shows a quota message, opens the circuit breaker, and loses no data | Pytest with a fake provider |

## 10. Success metrics

Product quality metrics are measured by the eval suite. Targets are set **after** the baseline run; none are claimed beforehand.

- Retrieval: recall@5, context precision, context recall
- Answer: faithfulness, citation correctness, correct refusal rate on negative questions
- Agent: tool-selection accuracy, tool-execution success, approval-gate compliance (must be 100%)
- Operations: p50/p95 latency, tokens per run, error rate
- Portfolio: demo reachable, one-click demo sign-in works, README shows real eval numbers

## 11. Risks and constraints

| Risk | Impact | Mitigation |
|---|---|---|
| Free inference rate limits or terms change | Chat stops on the public demo | Provider abstraction, circuit breaker, second free provider, local Ollama fallback |
| Free backend sleeps or has little RAM | Slow first request; ingestion OOM | In-process CPU embeddings kept small, streamed parsing, page caps, UI wake notice |
| Free DB pauses after inactivity | Demo down | Scheduled keep-alive via GitHub Actions cron (free) where terms allow; documented |
| Small models pick tools badly | Weak agent demo | Strict tool schemas, few-shot system prompt, eval-measured model choice |
| 14-day timeline | Scope creep | MoSCoW above; "should" items only after the baseline |
| Public demo abuse | Quota drain | Per-user and global quotas, demo writes approval-gated, sign-in rate limit |

## 12. Future roadmap (not implemented)

Hybrid search and reranking (if not done in the MVP), DOCX/HTML ingestion, per-document ACLs, SSO, real ERP/OMS connectors, ticket system webhooks, multi-turn memory summarisation, online evaluation from user feedback, multi-language documents.
