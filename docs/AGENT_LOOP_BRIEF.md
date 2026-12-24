# HELIX AI: brief for designing an autonomous development agent

Extracted 2026-12-23 from the repository at commit `8646956` (branch `m9-deploy-readiness`). It describes the project, the rules, and the development loop as actually practised, so that an agent can be built to keep working on it. Every fact comes from the repo (`.claude/CLAUDE.md`, `docs/`, `wiki/`, code) or from recorded runs. Where something is unknown or unmeasured, it says so.

---

## 1. The project

**HELIX AI** is a portfolio AI SaaS: an enterprise knowledge and operations agent for a fictional construction-materials retailer.

- **Users:** portfolio evaluators (recruiters, AI hiring managers) using a public demo; inside the product, a customer-support agent. Roles: **Admin** (documents, evaluations, usage) and **Employee** (asks, looks up, requests actions).
- **Core features:**
  - RAG over uploaded policy documents, with validated citations.
  - A LangGraph agent with four allowlisted tools: `search_knowledge`, `get_order_status`, `lookup_product` (read) and `create_support_ticket` (write, needs human approval).
  - A live "permit" UI showing each agent step; an approval gate for writes.
  - Evaluation suites (retrieval, answer, agent) with an LLM judge; dashboard; per-user and global quotas; replay of recorded runs when the live model is unavailable.
- **Design direction:** "Permit to Work" (industrial work-permit visual language). Specified in `.impeccable/surfaces/src-app.md` and `docs/DESIGN_BRIEF.md`; recorded in `DESIGN.md`.
- **Budget:** strictly $0/month. Free tiers only. No paid APIs, no paid fallback in code.

### Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 16 (App Router, Cache Components), React 19, TypeScript, Tailwind 4, shadcn/radix, lucide-react |
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy 2 async, Alembic, uv |
| AI | LangGraph (Postgres checkpointer), langchain-groq; embeddings in-process with fastembed `BAAI/bge-small-en-v1.5` (384-d) |
| Data | PostgreSQL 17 + pgvector |
| LLM | Groq free tier: `openai/gpt-oss-20b`, fallback `openai/gpt-oss-120b`. Offline `fake` model is the default for local work and tests |
| Tests | pytest, Vitest, Playwright + axe-core |
| Infra | Docker Compose locally; GitHub Actions workflows (CI, eval, deploy, maintenance) written but never run on GitHub; target hosting Vercel Hobby (not deployed) |

### Status

- Milestones M0–M9 (bootstrap, DB/auth, ingestion, RAG, agent core, approval, frontend, chat UI, evaluation/dashboard, QA/deploy prep) are all accepted by the author on local evidence. Post-M9 fix rounds are merged.
- 112 commits. No git remote. Not deployed.
- Latest measured gates (2026-12-23): API pytest 258 pass; Vitest 194 pass; Playwright 33/33; Compose smoke passed; ruff, mypy, lint, typecheck, build, bundle secret scan, gitleaks, actionlint and the design detector all clean.
- The one unchecked Definition of Done item: "Evaluation dataset runs successfully". No real-model run has completed every suite; the free Groq quota stops them (details in §8).

---

## 2. Where the knowledge lives

Read in this order. An agent should load these as context, not re-derive them.

| File | Contents |
|---|---|
| `.claude/CLAUDE.md` | The agent instructions: commands, rules, engineering rules, wiki rules. Authoritative |
| `AGENTS.md` | Next.js 16 rule: read `node_modules/next/dist/docs/` before writing Next code (APIs differ from older versions) |
| `PRODUCT.md` | Product, users, purpose |
| `docs/PRD.md`, `docs/TECHNICAL_REQUIREMENTS.md` | Requirements and acceptance criteria |
| `docs/ARCHITECTURE.md`, `docs/DATABASE.md`, `docs/API.md`, `docs/ADR.md` | Design and decisions (ADR-0001 to 0009) |
| `docs/IMPLEMENTATION_PLAN.md` | Milestone plan M0–M9 |
| `docs/PROGRESS.md` | Evidence log per milestone and fix round, deferred minors, and the **Definition of Done list (the requirement status of record)** |
| `docs/EVAL_REPORT.md` | Evaluation method, every real-model result, limits |
| `docs/DEPLOYMENT.md` | Deployment runbook (not executed) and what must be confirmed before provisioning |
| `wiki/index.md` and pages | Learned working knowledge: codebase map, LLM/quota behaviour, eval history, dev loop traps, UI patterns. `wiki/log.md` is append-only |
| `DESIGN.md`, `docs/DESIGN_BRIEF.md`, `.impeccable/` | Design system and direction |

---

## 3. Hard rules (never break; from `.claude/CLAUDE.md` and the master prompt)

**Money and infrastructure**
- $0 only. No paid APIs, no paid infrastructure, no credit-based trials, no silent fallback to a paid API.
- No deploy, provisioning, DNS or nameserver change without the author's explicit approval. Do not invent a domain name.
- Never push. There is no remote.

**Security and data**
- Never read or write `env/.env` (it holds `GROQ_API_KEY`). Use `env/.env.example` for reference and Compose override files for config. A hook enforces this.
- Never commit secrets. Never log secrets or document text.
- Tenant data: org, user and role come from the session only. A foreign-org ID returns 404, and that needs a test.
- The LLM never runs SQL. Tools are allowlisted, validated and permission-checked. Writes need human approval.
- Validate input on the server; never rely on frontend-only security.

**Honesty**
- Never fabricate citations, eval numbers, test results, logs or screenshots.
- Report status as **implemented** (in the code), **tested** (a test ran and passed), **partially tested**, or **unverified**. A skipped test is not a pass.
- A checked Definition of Done box means verified work with evidence.
- Never claim an eval improvement without a measurement.

**Engineering**
- TDD: write the failing test first, run it, see it fail for the right reason, then implement.
- Never weaken, skip or delete a test to get green. Never hide or swallow an error.
- Inspect existing code before changing it; follow existing patterns; no unnecessary dependencies; no mock data in place of real functionality.
- "Production quality" means every gate passes (§6).
- UI follows the Permit to Work brief. Never copy the direction contract text into shipped code.
- No infinite retry loops.

---

## 4. Permission tiers for an autonomous agent

| Tier | Actions | Rule |
|---|---|---|
| **Do freely** | Read code and docs; create branches; edit code and tests; run gates, Compose, Playwright, the detector, gitleaks, actionlint; rebuild containers; commit on a work branch; update PROGRESS and the wiki | Reversible local work. Decide and record the choice (PROGRESS or commit message) |
| **Ask first** | Merging into the milestone branch, deleting branches (the author has asked for each so far); running real-model evals or anything that spends the shared daily Groq quota; scope cuts or requirement changes; security-model changes; deleting files | Present one clear question and wait |
| **Never without explicit approval** | Deploying; provisioning; DNS; paid services; payment methods; reading `env/.env`; pushing; destructive operations on data the author did not create | Stop and ask |

A safety check has blocked deletes of some files before; do not work around a blocked action, report it.

---

## 5. The development loop (as practised in M0–M9 and after)

One loop iteration handles one task (a milestone task, a review finding, a deferred minor, or a user request).

1. **Orient.** Read `.claude/CLAUDE.md`, `wiki/index.md` and only the wiki pages and `docs/` sections the task touches. Check `git status` and the current branch. Check the Definition of Done and deferred minors in `docs/PROGRESS.md` for related work.
2. **Scope.** List every place the change must reach: callers, tests, fixtures, config, docs. Grep callers before changing a shared function. Choose the smallest complete change.
3. **Branch.** Create a work branch off the current milestone branch (e.g. `m9-resilience`). Branches stack; there is no main.
4. **RED.** Write the failing test (pytest in `api/tests/`, Vitest next to the component as `*.test.tsx`, Playwright in `tests/e2e/`). Run it and confirm it fails for the expected reason.
5. **GREEN.** Implement the minimum. Re-run the test, then the whole relevant suite.
6. **Gates.** Run the full gates (§6). UI changes: rebuild the web container, then Playwright. API changes: rebuild the api container before smoke, e2e or CLI runs. Write long output to a file and read its tail plus the exit code.
7. **Record.** Add an entry to `docs/PROGRESS.md` with commands and real results. Update affected wiki pages and append to `wiki/log.md`. Update `docs/EVAL_REPORT.md` for any eval change.
8. **Commit.** Conventional commit message, ending with the attribution trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` (from the session's harness; adjust for another tool). Run gitleaks after commits that touch data files.
9. **Report.** Small fixes: what changed, tests run with results, limits. Milestones and features: request, what was built, files, tests run, actual results, limits, remaining work, evidence. End with what was skipped or unchecked.
10. **Integrate** only when the author asks: fast-forward merge (`git merge --ff-only`) into the milestone branch, then delete the work branch if asked.

Milestone-scale work additionally used: a written plan in `docs/superpowers/plans/`, execution task by task with a progress ledger, a design finish review, and one final whole-branch code review by a fresh reviewer, whose Critical/Important findings were fixed test-first and whose minors were recorded as "Deferred minors" in PROGRESS.

---

## 6. Commands and gates (exact)

Run from the repo root unless the command `cd`s. Every `docker compose` command below runs on the isolated `helix-e2e` project: export `COMPOSE_PROJECT_NAME=helix-e2e COMPOSE_FILE=docker-compose.yml:docker/compose.e2e.yml` first (full list in the header of `docker/compose.e2e.yml`). Never run Compose on the default `helix` project: it is the author's own stack, and `docker compose config` there reads `env/.env`.

| Gate | Command | Notes |
|---|---|---|
| Postgres for API tests | `docker compose up -d --wait db` (helix-e2e: port 15432) | Tests drop and recreate `helix_test` and `helix_migrate_test`, so they can run during e2e |
| API | `cd api && TEST_PG=postgresql+psycopg://helix:helix@localhost:15432 uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app` | `TEST_PG` is required; the suite refuses a missing value and the developer's `:5432` (only CI may use it). Autofix first: `uv run ruff check --fix -q . ; uv run ruff format -q .` |
| Web | `pnpm test && pnpm lint && pnpm typecheck && API_ORIGIN=http://localhost:8000 pnpm build` | |
| Bundle secrets | `scripts/check_bundle_secrets.sh` | After a build |
| Stack | `docker compose up -d --build --wait` then `SMOKE_WEB_URL=http://localhost:13000 SMOKE_API_URL=http://localhost:18000 scripts/smoke_compose.sh` | helix-e2e; the override forces the `fake` model. End with `docker compose down -v` |
| E2E | `pnpm e2e` | Needs the isolated `helix-e2e` stack (`docker/compose.e2e.yml`, variables in its header) and a prior smoke run against it (it records the replay showcase). The suite refuses any other target. About 1 minute for 33 tests. devagent's own e2e gate runs `scripts/e2e_sandbox.sh` inside its sandbox instead (no Compose) |
| Rebuild one service | `docker compose up -d --build --wait web` (or `api`), helix-e2e | Containers run built images; forgetting this tests old code |
| Workflows | `docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:latest -color` | Needs a git repo |
| Secrets in history | `docker run --rm -v "$PWD:/repo" zricethezav/gitleaks:latest git /repo --redact --exit-code 1` | |
| Design detector | impeccable plugin: `scripts/impeccable detect --json src/app src/components` | Expect `[]` |
| Screenshots | `node scripts/capture_screens.mjs` | Writes to git-ignored `.impeccable/review/` |
| API types | `scripts/gen_api_types.sh` | Regenerates `src/lib/api/schema.d.ts`; never hand-edit it |
| DB query | `docker compose exec -T db psql -U helix -d helix -Atc "<sql>"` | helix-e2e only; never the developer's `helix-db-1` |

---

## 7. Environment facts and traps

- Host: macOS (zsh), Docker Desktop, uv, pnpm, Node. **macOS has no `timeout`.**
- A pipe like `cmd | tail` reports `tail`'s exit code. Capture output to a file and echo `$?`.
- If the Mac sleeps mid-run, Playwright fails with `net::ERR_NETWORK_IO_SUSPENDED`. Rerun the failed specs, then the full suite for a clean result.
- Playwright: below the md breakpoint, tables stack and `tbody a` is hidden; use visible-link selectors (`v(...)` in `tests/e2e/helpers.ts`). While a Radix dialog or sheet is open, the rest of the page is `aria-hidden`.
- The Playwright `sql` helper is synchronous and bounded with a 20 s timeout.
- Demo sign-in buttons: "Demo employee", "Demo admin".
- Run events arrive over SSE as `id: N\nevent: X\ndata: {...}\n\n`.
- Switching the API to Groq: a Compose override file **outside the repo** setting `LLM_PROVIDER: groq`, `LLM_MODEL: openai/gpt-oss-20b`, `LLM_FALLBACK_MODELS: openai/gpt-oss-120b`; run `docker compose -f docker-compose.yml -f <override> up -d --build --wait api`. Return with `docker compose up -d --wait api`. Always switch back to `fake` when done.

---

## 8. LLM and evaluation operations

**Model calls** (`api/app/infrastructure/llm/guarded.py`): slots tried in order. On 429, the breaker opens until `Retry-After` (or next UTC midnight without a header). All slots open, or the global daily call cap reached, means `quota_exceeded`. A provider-rejected tool call (`tool_use_failed`) and a dropped connection are each retried once on the same model. Breakers are in table `llm_breakers` (`open_until` tells when a model is usable).

**Observed Groq free tier** (2026-12-22/23):
- A short Retry-After is the per-minute limit; `--pace-s 20` avoids it (`--pace-s 3` did not).
- A long Retry-After (15–40 min) follows heavy same-day use and behaves like a rolling daily token budget. One full run used about 93K tokens on `gpt-oss-120b` before both models were blocked.
- Groq validates tool arguments against the JSON schema server-side.
- Groq occasionally drops connections.

**Eval commands** (inside the api container):
- `python -m app.cli.run_eval --suite retrieval` (no model calls, deterministic)
- `python -m app.cli.run_eval --suite full --pace-s 20` (60 retrieval + 24 answer + 22 agent)
- `python -m app.cli.run_eval --suite agent --pace-s 20` (22 agent cases only)

Results go to `/app/evals/results/` inside the container; copy out with `docker compose cp`. Only one eval runs per org (409 otherwise). A killed run stays `RUNNING` until reaped (10 min retrieval, 2 h full/agent); set it `FAILED` with `completed_at = now()` instead of waiting. A run that stops on quota is `FAILED` with `summary.stopped = "quota_exceeded"` and keeps the cases it scored.

**Real-model results so far:** best run `df57d3a6` (committed as `api/evals/results/full-v1-openai_gpt-oss-20b-2026-12-23.json`): all 24 answer cases (citation correctness 0.9583, faithfulness 1.0 over 19 judged) and 8 of 22 agent cases (tool selection and execution 1.0). Retrieval: recall@5 1.0, MRR 0.925, 58/60 pass at threshold 0.60.

---

## 9. Open work (backlog)

**Next actions, in recommended order**
1. Run `--suite agent --pace-s 20` against Groq on a day with untouched quota (needs the author's go-ahead). That measures the 14 agent cases after `agt-008`, including every approval-gate case, and exercises the new tool-call and connection retries for real. Then update EVAL_REPORT, PROGRESS and `wiki/evaluations.md`, and ask the author whether the two partial runs together satisfy the open Definition of Done item.
2. Deployment: blocked on explicit approval. `docs/DEPLOYMENT.md` lists what must be confirmed before provisioning (Vercel Deploy Hook, `API_ORIGIN`, root directory, `uv.lock`, 500 MB limit, private services, Hobby pricing).

**Deferred minors recorded in `docs/PROGRESS.md`** (verify each against the code before working on it; several were fixed later):
- Auth/platform (M1): readiness on an unmigrated DB returns 503 instead of `behind`; no advisory lock on concurrent `alembic upgrade`; no `RateLimit-*` headers; no Origin check on unsafe requests; register has no rate limit; no `Cache-Control: no-store` on authenticated JSON; a failed login clears a valid session cookie.
- Ingestion (M2): deleting a document mid-ingestion returns 500; filenames over 200 characters lose their extension; one bad UTF-8 byte switches TXT decoding to cp1252; chunked upload over 10 MB via :3000 gets 422 instead of 413; paragraph breaks become spaces in chunks.
- RAG/eval (M3): a failed eval returns 201 with FAILED; the retrieval dataset is saturated (recall@5 1.0 everywhere, so chunking cannot be compared; needs a harder dataset v2).
- Agent (M4): a 429 after tokens streamed does not trip the breaker; a fractional `Retry-After` opens the breaker until midnight; timeouts store no assistant message; order and product fields reach the model unfenced; 10 history messages can exceed the budget in long chats; ORD/SKU patterns reject lowercase; tool names may appear as pseudo-citations in answer text; a missing `GROQ_API_KEY` fails on first chat, not at startup.
- Frontend (M6/M7): document detail loads every chunk; the 4 MB client cap is hardcoded; a refused first send leaves an empty conversation; the disabled composer and closing gate drop keyboard focus; "Open conversation" 404s for an admin on another user's run; no "Cancelled" runs filter.
- Eval/settings (M8): the judge cache key lacks the context hash and judge model; the public replay stream and password check have no rate limit; session and CSRF are not rotated after a password change; an unexpected suite exception drops scored rows; no `--approve-note` option.
- Code shortcuts (`grep -rn "shortcut:" api/app src`): forward-only paging on agent runs; knowledge list shows the first 100 documents only; a short password denylist; markdown markers split by a citation code stay raw.

**Known limits of recent fixes (unverified against Groq):** the tool-call retry matches Groq's documented `tool_use_failed` code, which no logged run has shown; the connection retry matches exception class names; the middle-dot font shim falls back to zero width if no listed system font exists.

---

## 10. Signals an agent loop can use

| Signal | Where |
|---|---|
| Requirement status | Definition of Done list at the end of `docs/PROGRESS.md` |
| What was last done | Latest `docs/PROGRESS.md` entry, `wiki/log.md`, `git log --oneline` |
| Open tasks | §9 above; "Deferred minors" lines in PROGRESS; `shortcut:` comments |
| Health of the tree | The gates in §6; `git status` must be clean between iterations |
| Quota state | `select model, open_until from llm_breakers`; one Groq-heavy run per day at most |
| Eval slot | `select id, status from evaluation_runs where status = 'RUNNING'` |

**Stop conditions:** a gate fails and the cause is not understood after investigation; a task needs a Tier "Ask first" or "Never" action (§4); a requirement is unclear enough that any path is a guess; the free quota is spent. In each case: say exactly what blocks it, never mark it complete, never substitute an easier implementation silently, propose a next step and wait.
