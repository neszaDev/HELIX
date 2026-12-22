# M9 QA, Design Finish, Deployment Prep and Portfolio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prove HELIX AI end to end in a real browser, close the accessibility and design gaps, ship the CI/deploy/eval/maintenance workflows and the final `vercel.json` without deploying, and document the project for a recruiter with measured numbers only.

**Architecture:** Playwright specs in `tests/e2e/` replace the ad-hoc `tests/e2e-probe-m7.mjs` and `tests/e2e-probe-m8.mjs` probes and run against the Compose stack (fake LLM) on `:3000`. A small `app.cli.maintenance` CLI backs the nightly workflow. Workflows and `vercel.json` are written and linted locally; nothing is provisioned or deployed.

**Tech Stack:** Playwright 1.66 + `@axe-core/playwright`, FastAPI CLI + pytest, GitHub Actions (linted with `actionlint` in Docker), Vercel Services (Beta) config, Impeccable detector + finish reviewer + documenter.

**Spec:** `docs/IMPLEMENTATION_PLAN.md` § M9, `docs/DEPLOYMENT.md` §§ 3, 5, 6, the master prompt `HelixAI.md` (§ 11 Definition of Done), `docs/PRD.md`.

## Global Constraints

- $0 infrastructure. No paid APIs, no paid fallback in code, no trial credits.
- No deploy, provisioning, DNS or nameserver change, and no `git push`, without the author's explicit approval. The runbook in DEPLOYMENT.md §3 is NOT executed in this plan.
- Never read or write `env/.env`; real-model runs use the scratch override `groq.override.yml` only.
- Never commit secrets. `env/*.example` keeps placeholders only.
- Never fabricate citations or eval numbers. EVAL_REPORT and README quote only numbers present in committed `api/evals/results/*.json` files or PROGRESS.md evidence, each with its source.
- A checked DoD box represents verified work; otherwise it stays unchecked with the reason.
- TDD: failing test first. The e2e spec is the failing test for UI fixes found by it.
- UI changes follow `.impeccable/surfaces/src-app.md` and `docs/DESIGN_BRIEF.md`; read the impeccable craft floor before any UI edit; never copy the direction contract into shipped code.
- Next 16: consult `node_modules/next/dist/docs/` before writing Next code (`not-found.tsx`).
- Do not commit `api/evals/results/full-v1-fake-2026-12-22.json`.

## Review Focus

1. **Spec order dependence.** Each spec file must pass when run alone (`pnpm e2e tests/e2e/<file>`) on a freshly seeded stack, not only after another spec. Pinned by running every spec file alone once in Task 2 Step 6.
2. **Demo reset deleting the wrong rows.** Maintenance must never delete the seeded catalogue, seeded documents, showcase runs or their tickets, or any non-demo org's data. Pinned by `test_demo_reset_keeps_seed_showcase_and_other_orgs` (Task 5).
3. **Mid-stream reload losing the run.** A reload during streaming must not cancel the run or show a blank thread; the answer comes back by polling. Pinned by `sse-reconnect.spec.ts` (Task 3).
4. **Secrets in the client bundle.** No `GROQ_API_KEY`, `gsk_`, `SESSION_SECRET` or `DATABASE_URL` value in `.next/static`. Pinned by `scripts/check_bundle_secrets.sh` against a production build (Task 6).
5. **Axe passes because the page had not rendered.** a11y checks must wait for page content (not the loading skeleton) before scanning. Pinned by a `waitFor` on each route's heading in `a11y.spec.ts` (Task 4).

---

### Task 1: Playwright harness, auth and knowledge specs

**Files:**
- Create: `playwright.config.ts`, `tests/e2e/helpers.ts`, `tests/e2e/auth.spec.ts`, `tests/e2e/knowledge.spec.ts`
- Modify: `package.json` (script `"e2e": "playwright test"`), `vitest.config.mts` (exclude `tests/e2e/**` if Vitest picks it up), `eslint.config.mjs` only if lint fails on the new files

**Interfaces:**
- Produces (`tests/e2e/helpers.ts`):
  - `v(locator: Locator): Locator` — visible-only filter (Next 16 keeps hidden `<Activity>` copies).
  - `sql(query: string): string` — `docker compose exec -T db psql -U helix -d helix -Atc`.
  - `signInDemo(page: Page, who: "Demo agent" | "Demo admin"): Promise<void>` — clicks the demo button on `/login`, waits for `/chat`.
  - `registerUser(page: Page): Promise<{ email: string; password: string }>` — registers a unique `e2e-<ts>@helix-e2e.test` user and org via `/register`, lands on `/chat`.
  - `ask(page: Page, text: string): Promise<void>` — fills the Message box and presses Enter.
  - `noHorizontalScroll(page: Page): Promise<boolean>`.
  - A fixture or `test.afterEach` that fails the test on any `pageerror` or console `error`.
- `playwright.config.ts`: `testDir: "tests/e2e"`, `baseURL: process.env.WEB_URL ?? "http://localhost:3000"`, `workers: 1`, `fullyParallel: false`, Chromium only, viewport 1440×900, `retries: 0`, trace `retain-on-failure`, `outputDir` under `test-results/` (git-ignored). No `webServer`: the Compose stack is a precondition stated in a header comment.

- [ ] **Step 1: Write `auth.spec.ts`**
  - `sign in as demo agent lands on chat` — `signInDemo(page, "Demo agent")`; URL ends `/chat`; the user menu shows "Demo Support Agent".
  - `register creates an org and signs in` — `registerUser`; URL ends `/chat`.
  - `wrong password shows an inline error` — on `/login`, the registered email + `"wrong-password-1"`; an alert containing "Incorrect email or password" (copy as the form ships it; read `LoginForm.tsx`) and URL stays `/login`.
  - `sign out returns to login and protects app routes` — sign out from the user menu; `page.goto("/chat")` ends on `/login`.
  - `session cookie flags` — after sign-in, the session cookie from `context.cookies()` has `httpOnly: true` and `sameSite: "Lax"`.
- [ ] **Step 2: Write `knowledge.spec.ts`**
  - `admin uploads a PDF and it becomes Ready` — `registerUser`; upload a 1-page PDF generated in the test (write `tests/e2e/fixtures/returns-policy.pdf` once, committed, built with `api/app/cli/pdf.py:text_pdf` via `docker compose exec -T api python -c ...` and copied in; text contains "Opened tile boxes can be returned within 30 days"); the row reaches "Ready" within 60 s; opening it shows the document detail page with a chunk count > 0.
  - `a renamed .exe is rejected` — upload a file named `tool.pdf` whose bytes start with `MZ`; an error naming the file type is shown and no row is added.
  - `demo visitors cannot upload` — `signInDemo(page, "Demo agent")`; `/knowledge` shows no enabled upload control (as M6 ships it).
- [ ] **Step 3: Run against the running Compose stack and verify failure first**
  Run: `pnpm e2e tests/e2e/auth.spec.ts tests/e2e/knowledge.spec.ts`
  Expected before `playwright.config.ts` exists: FAIL (no config / no tests found). After the config: each test either passes or fails on a real product mismatch; a mismatch is a spec or product defect to rule on, never a retry.
- [ ] **Step 4: Make both files pass; run `pnpm test && pnpm lint && pnpm typecheck`**
  Expected: e2e PASS; Vitest count unchanged (176); lint and typecheck clean.
- [ ] **Step 5: Commit** `test(e2e): Playwright harness with auth and knowledge specs`

### Task 2: Master journey, runs and evaluations specs (probes retired)

**Files:**
- Create: `tests/e2e/chat-agent-approval.spec.ts`, `tests/e2e/runs.spec.ts`, `tests/e2e/evaluations.spec.ts`
- Delete: `tests/e2e-probe-m7.mjs`, `tests/e2e-probe-m8.mjs` (every check they make moves into a spec; list the mapping in the commit body)
- Modify: references to the probes in `docs/PROGRESS.md` (history entries stay as written; add a note only in the M9 entry), `CLAUDE.md` is unchanged

**Interfaces:**
- Consumes: Task 1 helpers.

- [ ] **Step 1: Write `chat-agent-approval.spec.ts` — the master-prompt journey, one serial test as one registered user**
  `login → upload → ingest → ask → citation → agent tool → approval → ticket → history → run eval`:
  1. `registerUser`; upload `tests/e2e/fixtures/returns-policy.pdf`; wait for "Ready".
  2. `ask(page, "Can a customer return opened boxes of floor tiles?")`; an "Open source" citation button appears within 30 s; clicking it opens the passage viewer containing "30 days".
  3. The permit shows a `search_knowledge` step.
  4. `ask(page, "Raise a ticket: ORD-1042 arrived with damaged tiles")`; "Approve ticket" appears; click it; the permit shows "Approved" and a ticket code matching `/TKT-\d+/` (use the code format the app renders).
  5. `sql("select count(*) from support_tickets t join users u on u.id = t.created_by where u.email = '<email>'")` returns `1`.
  6. `/agent-runs` lists both runs for this user; opening the ticket run shows the approval decision.
  7. `/evaluations` → "Run retrieval suite" → lands on `/evaluations/<uuid>` with "Completed" and a scoreboard table.
  Ruling allowed: if ORD-1042 does not exist in a new org (business data is seeded per demo org only), ask without the order number and assert on the ticket alone; ledger it.
- [ ] **Step 2: Write `runs.spec.ts`** — port the M7 probe's runs and chat-layout checks: history list, run detail trace (tool call inspector opens, shows arguments), reject path ("Reject" → "Rejected", no ticket row), and the chat layout with no horizontal scroll at 1440, 1024 and 390 widths.
- [ ] **Step 3: Write `evaluations.spec.ts`** — port the M8 probe's dashboard, evaluations, settings, quota meter and replay checks (all 29), grouped as tests: `dashboard`, `evaluations scoreboard`, `settings profile and password`, `quota meter`, `showcase replay`. Replay depends on `scripts/smoke_compose.sh` having recorded the showcase; the test skips with a clear reason via `test.skip(sql("select count(*) from agent_runs where is_showcase") === "0", "run scripts/smoke_compose.sh first")`.
- [ ] **Step 4: Run** `pnpm e2e` — Expected: all specs PASS.
- [ ] **Step 5: Delete both probe files; grep for `e2e-probe` outside `docs/PROGRESS.md` history and `.superpowers/`** — Expected: no remaining references in scripts or workflows.
- [ ] **Step 6: Run each spec file alone once** (`for f in tests/e2e/*.spec.ts; do pnpm e2e "$f" || echo "FAIL $f"; done`) — Expected: no FAIL line (Review Focus 1).
- [ ] **Step 7: Commit** `test(e2e): master journey, runs and evaluations specs replace the M7/M8 probes`

### Task 3: SSE reconnect spec (RF3)

**Files:**
- Create: `tests/e2e/sse-reconnect.spec.ts`
- Modify (only if the spec fails): `src/components/chat/use-run.ts` and its Vitest test

- [ ] **Step 1: Write the spec** `a reload mid-stream recovers the finished answer`:
  sign in as demo agent; ask the policy question; wait until the first `token` has rendered (the answer region has non-empty text) but before "Open source" appears; `page.reload()`; expect the same conversation (URL keeps its conversation id, or open it from the history list), the full answer and at least one "Open source" citation within 30 s; `sql("select status from agent_runs where id = '<run id>'")` is `COMPLETED`. Get the run id from `/api/v1/agent-runs?limit=1` via `page.request`.
  Second test `going offline mid-stream shows a reconnect state and recovers`: `context.setOffline(true)` after the first token, wait 2 s, `setOffline(false)`; the answer and citation appear without a reload.
- [ ] **Step 2: Run** `pnpm e2e tests/e2e/sse-reconnect.spec.ts` — Expected: PASS, or FAIL on a real recovery gap. On FAIL: write the failing Vitest reducer/hook test for the gap first, fix `use-run.ts`, re-run both.
- [ ] **Step 3: Commit** `test(e2e): SSE reconnect recovers a run after reload or a dropped connection`

### Task 4: Accessibility on every route, and the not-found page

**Files:**
- Create: `tests/e2e/a11y.spec.ts`, `src/app/not-found.tsx`
- Modify: `package.json` / `pnpm-lock.yaml` (dev dependency `@axe-core/playwright`, MPL-2.0, free), and whatever components the scan flags

- [ ] **Step 1: Add the dependency** `pnpm add -D @axe-core/playwright`.
- [ ] **Step 2: Write `a11y.spec.ts`** — one test per route at 1440 and at 390 widths, each waiting for the route's main heading before scanning (Review Focus 5), then `new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()` and `expect(violations).toEqual([])` (print `id`, `impact`, first target on failure). Routes: `/login`, `/register`, `/chat` (empty and after one answered question), `/knowledge`, `/knowledge/<first doc id>`, `/agent-runs`, `/agent-runs/<first run id>`, `/dashboard`, `/evaluations`, `/evaluations/<first run id>`, `/settings`, and `/does-not-exist` (404). Signed in as demo admin for app routes. Also a keyboard test: on `/chat`, Tab reaches the skip link first (if the shell has one) and the Message box within 10 presses; the approval gate test keeps focus inside the gate (port from M7 if already covered in Vitest, otherwise assert `document.activeElement` is the Approve button after the gate opens).
- [ ] **Step 3: Run** `pnpm e2e tests/e2e/a11y.spec.ts` — Expected: FAIL at least on `/does-not-exist` (no designed not-found page yet) or on real violations; record each violation id.
- [ ] **Step 4: Read the impeccable craft floor; build `src/app/not-found.tsx`** per `.impeccable/surfaces/src-app.md`: a plain Operate-mode page in the Permit-to-Work language with the heading "Page not found", one sentence, and a link back to `/chat`; `<title>` "Not found · HELIX AI". Fix every flagged violation at its source component; each fix that changes behaviour gets a Vitest test first.
- [ ] **Step 5: Run** `pnpm e2e tests/e2e/a11y.spec.ts && pnpm test && pnpm lint && pnpm typecheck` — Expected: all PASS, `violations` empty on every route.
- [ ] **Step 6: Commit** `test(a11y): axe on every route; designed not-found page; fixes`

### Task 5: Maintenance CLI and the GitHub workflows

**Files:**
- Create: `api/app/cli/maintenance.py`, `api/tests/test_maintenance.py`, `.github/workflows/deploy.yml`, `.github/workflows/eval.yml`, `.github/workflows/maintenance.yml`
- Modify: `.github/workflows/ci.yml` (add `e2e` job, wire into `ci-gate`), `docs/DEPLOYMENT.md` §3 step 5 and §5 (real command names)

**Interfaces:**
- Produces (`app/cli/maintenance.py`):
  - `async def purge(db: AsyncSession, now: datetime) -> dict[str, int]` — deletes `sessions` with `expires_at <= now` or `last_seen_at <= now - IDLE_TIMEOUT` (reuse the predicate in `auth/service.py:84`), and `usage_counters` with `window_start < now - timedelta(days=2)`. Returns `{"sessions": n, "counters": n}`. Commits.
  - `async def reset_demo(db: AsyncSession, now: datetime) -> dict[str, int]` — in demo orgs only (`Organization.is_demo`), older than `now - timedelta(hours=24)`: first deletes `support_tickets` whose `tool_call_id` belongs to a non-showcase run, then deletes conversations that contain no showcase run (cascade removes runs, tool calls, llm calls, messages). Returns `{"tickets": n, "conversations": n}`. Commits.
  - `main()` runs `purge` then `reset_demo` then the idempotent `seed` (`app.cli.seed.main`), and prints counts only (no document text, no secrets). Run as `python -m app.cli.maintenance`.

- [ ] **Step 1: Write failing tests in `api/tests/test_maintenance.py`**
  - `test_purge_removes_expired_sessions_and_old_counters_only` — one expired session, one idle-timed-out session, one live session; counters at `now - 3d` and `now - 1h`; after `purge`: the live session and the 1 h counter remain; result `{"sessions": 2, "counters": 1}`.
  - `test_demo_reset_removes_old_visitor_conversations_and_their_tickets` — a demo-org conversation 25 h old with a run whose tool call created a ticket; after `reset_demo`: conversation, run and ticket gone.
  - `test_demo_reset_keeps_seed_showcase_and_other_orgs` — keeps: a showcase run's conversation and its ticket (25 h old), a demo conversation 1 h old, a non-demo org's 25 h old conversation and ticket, seeded products/orders/documents (counts unchanged).
  Run: `cd api && uv run pytest tests/test_maintenance.py -q` — Expected: FAIL (`ModuleNotFoundError: app.cli.maintenance`).
- [ ] **Step 2: Implement `app/cli/maintenance.py`**; run the same command — Expected: PASS.
- [ ] **Step 3: Write the workflows** (DEPLOYMENT.md §5 is the spec):
  - `ci.yml`: new job `e2e` — `docker compose up --build -d --wait`, `scripts/smoke_compose.sh`, `pnpm install --frozen-lockfile`, `pnpm exec playwright install --with-deps chromium`, `pnpm e2e`, upload `test-results/` on failure; add `e2e` to `ci-gate.needs` and its condition.
  - `deploy.yml`: `on: workflow_run` of `CI` completed on `main`, job runs only if `conclusion == 'success'`; `environment: production`; steps: `uv sync --frozen`, `uv run alembic upgrade head` with `DATABASE_URL: ${{ secrets.NEON_DATABASE_URL_DIRECT }}`, `uv run python -m app.cli.seed`, then poll `${{ vars.PRODUCTION_URL }}/api/v1/health/ready` up to 10 times at 30 s (bounded, no infinite retry) expecting 200. Header comment: inert until the author provisions Neon/Vercel and sets the secret and variable.
  - `eval.yml`: `workflow_dispatch` with inputs `suite` (`answer|agent|full`, default `full`) and `pace_s` (default `3`); runs Postgres service + `alembic upgrade head` + `app.cli.seed` + `uv run python -m app.cli.run_eval --suite ... --pace-s ...` with `LLM_PROVIDER=groq`, `GROQ_API_KEY: ${{ secrets.GROQ_API_KEY }}`; uploads `api/evals/results/*.json` as an artifact. No auto-commit (results reach the repo by a human PR).
  - `maintenance.yml`: `schedule: cron "0 3 * * *"` + `workflow_dispatch`; runs `python -m app.cli.maintenance` against `NEON_DATABASE_URL_DIRECT`, then `pg_dump` piped to `gpg --batch --symmetric --cipher-algo AES256 --passphrase "$BACKUP_PASSPHRASE"` into an artifact with `retention-days: 7`. Pin Postgres client version to 17.
  - All: `permissions: contents: read` at top level, actions pinned to the same majors as `ci.yml`, `concurrency` groups, `timeout-minutes` on every job.
- [ ] **Step 4: Lint the workflows**
  Run: `docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:latest -color`
  Expected: exit 0, no output.
- [ ] **Step 5: Run the API gate** `cd api && uv run ruff check --fix -q . ; uv run ruff format -q . ; uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app` — Expected: all green.
- [ ] **Step 6: Run `python -m app.cli.maintenance` once inside the Compose api container** — Expected: prints counts, exits 0, `scripts/smoke_compose.sh` still passes afterwards.
- [ ] **Step 7: Commit** `feat(ops): nightly maintenance CLI; deploy, eval and maintenance workflows; e2e in CI`

### Task 6: Final `vercel.json`, bundle secret check, production build and security evidence

**Files:**
- Create: `vercel.json`, `scripts/check_bundle_secrets.sh`
- Modify: `docs/DEPLOYMENT.md` §3 step 4 (the verified config shape and the doc URL it was checked against, with the date)

- [ ] **Step 1: Check the current Vercel Services (Beta) config schema** on vercel.com docs (web fetch; no account, no CLI login). Record the doc URL and the date in DEPLOYMENT.md. If the docs no longer describe a card-free Python service for Hobby, stop that branch: write `vercel.json` for the Render fallback instead (frontend only, `API_ORIGIN` rewrite) and ledger the ruling.
- [ ] **Step 2: Write `vercel.json`** exactly per that schema: the Next.js app at the repo root, the FastAPI service from `api/` mounted at `/api`, `"$schema": "https://openapi.vercel.sh/vercel.json"`. No env values, no secrets.
- [ ] **Step 3: Validate** — `node -e "JSON.parse(require('fs').readFileSync('vercel.json'))"` exits 0, and the file validates against `https://openapi.vercel.sh/vercel.json` with `pnpm dlx ajv-cli validate --spec=draft7 -s <downloaded schema> -d vercel.json` (download into the scratchpad). Expected: valid. If the Services keys are not yet in the public schema, record that in DEPLOYMENT.md and rely on the doc check.
- [ ] **Step 4: Write `scripts/check_bundle_secrets.sh`** — greps `.next/static` (and `.next/server/app` for client reference manifests) for `gsk_`, `GROQ_API_KEY`, `SESSION_SECRET`, `DATABASE_URL`, `postgresql+psycopg://`, `-----BEGIN`; exits 1 listing files on any hit, 0 otherwise. Self-check: run it once against a scratch dir containing `gsk_test` — Expected: exit 1.
- [ ] **Step 5: Production build and scan** — `pnpm build && scripts/check_bundle_secrets.sh` — Expected: build succeeds, scan exit 0. `grep -nE "gsk_|sk-|password=" env/.env.example` — Expected: placeholders only.
- [ ] **Step 6: Security evidence** — `cd api && uv run pytest tests/test_security.py tests/test_auth.py tests/test_tools.py tests/test_approval.py -q` and `docker run --rm -v "$PWD:/repo" zricethezav/gitleaks:latest git /repo --redact --exit-code 1` — Expected: both exit 0. Record counts in the ledger for the PROGRESS entry.
- [ ] **Step 7: Commit** `chore(deploy): final vercel.json and a client-bundle secret check`

### Task 7: Design finish, documentation of the design system, screenshots

**Files:**
- Modify: components flagged by the reviewer; `DESIGN.md` and `.impeccable/design.json` (written by the `impeccable:impeccable-documenter` agent); `scripts/capture_screens.mjs` (add the not-found page)
- Create: `docs/screenshots/*.png` (curated subset: login, chat with permit and citation, approval gate, agent-run detail, knowledge, dashboard, evaluation scoreboard, replay; at 1440 and two at 390)

- [ ] **Step 1: Detector** — `impeccable detect --json src/app src/components` — Expected: `[]`; fix any finding first.
- [ ] **Step 2: Fresh screenshots** on the clean Compose stack: `node scripts/capture_screens.mjs` (after `scripts/smoke_compose.sh`).
- [ ] **Step 3: Finish review round 1** — dispatch `impeccable:impeccable-finish-reviewer` over the whole app (`src/app`, `src/components`, `.impeccable/review/*`), against `.impeccable/surfaces/src-app.md` and `docs/DESIGN_BRIEF.md`. Disposition `ship` ends the task at Step 5. Otherwise fix every material item (behaviour changes test-first), re-run detector, e2e and screenshots.
- [ ] **Step 4: Finish review round 2 (only if round 1 was not `ship`)** — same reviewer, new context. Fix its material items; stop after this round regardless and ledger any remaining item as deferred with the reviewer's words.
- [ ] **Step 5: Documenter** — dispatch `impeccable:impeccable-documenter` to record `DESIGN.md` and `.impeccable/design.json` from the shipped build (not-found now shipped; no surface left "planned" unless it truly is).
- [ ] **Step 6: Copy the curated screenshots** into `docs/screenshots/` with descriptive names; check each file visually once.
- [ ] **Step 7: Run** `pnpm test && pnpm lint && pnpm typecheck && pnpm e2e` — Expected: all PASS.
- [ ] **Step 8: Commit** `design: finish review fixes, design system docs and portfolio screenshots`

### Task 8: Real full evaluation attempt and EVAL_REPORT

**Files:**
- Create: `docs/EVAL_REPORT.md`; possibly `api/evals/results/full-v1-<model>-<date>.json` (only from a real run)

- [ ] **Step 1: Attempt one complete real full-suite run** against Groq through the scratch override, paced to stay under the free per-minute limits: `docker compose -f docker-compose.yml -f <scratch>/groq.override.yml up -d --wait` then `docker compose exec -T api python -m app.cli.run_eval --suite full --pace-s 3`. Bounded: one attempt. If the free daily quota stops it, keep the partial DB row out of the committed results and record the stop reason; do not retry in a loop.
- [ ] **Step 2: Restore the fake-model stack** (`docker compose up -d --wait` without the override).
- [ ] **Step 3: Write `docs/EVAL_REPORT.md`** — sections: what is measured (each metric's definition from `suites.py`/`judge.py`), datasets (sizes: retrieval suite, `answer.jsonl` 24, `agent.jsonl` 22), method (judge model, threshold 0.6, caching, pacing), results table (each number with its source file or PROGRESS line and the run date), what is not measured / limits (partial runs, judge bias, free-quota stops, small datasets), and how to reproduce (CLI and `eval.yml`). No number without a source.
- [ ] **Step 4: Verify every number** — for each figure in EVAL_REPORT, grep it in the cited source; Expected: every figure found.
- [ ] **Step 5: Commit** `docs: evaluation report from measured runs` (plus the results JSON if Step 1 completed).

### Task 9: README, PROGRESS M9 and the Definition of Done

**Files:**
- Create: `README.md`
- Modify: `docs/PROGRESS.md` (M9 entry + DoD boxes), `docs/DEPLOYMENT.md` §6 left unticked (not deployed)

- [ ] **Step 1: Final clean Compose gate** (background, `caffeinate`): `docker compose down -v && docker compose build --no-cache && docker compose up -d --wait && scripts/smoke_compose.sh && pnpm e2e`; plus the API gate and the web gate. Expected: all green; keep logs in the workspace.
- [ ] **Step 2: Write `README.md`** for a recruiter and an engineer: one-paragraph pitch, 2–3 screenshots from `docs/screenshots/`, what it does (RAG with verified citations, agent with allowlisted tools and human approval, evals, observability), architecture (Mermaid diagram: Next.js → FastAPI → Postgres/pgvector, LangGraph checkpointer, Groq/fake/Ollama), security model (session-only tenancy, 404 on foreign IDs, LLM never runs SQL, approvals for writes, quotas), measured quality (link EVAL_REPORT; numbers only as quoted there), run locally (`docker compose up --build`, demo buttons, `--profile local-llm`), tests (commands and counts from Step 1), $0 infrastructure and the not-yet-deployed status with a link to DEPLOYMENT.md, repo map, limits and next steps. No invented domain, no live URL.
- [ ] **Step 3: PROGRESS M9 entry** with the real evidence from Steps 1, Task 5–8 (counts, command lines, reviewer disposition, eval outcome), and the Definition of Done: tick a box only with evidence; for each still-open box write the reason (e.g. "Evaluation dataset runs successfully" depends on Task 8's outcome; deployment boxes stay open until the author approves provisioning).
- [ ] **Step 4: Commit** `docs: M9 README, evidence and Definition of Done`

---

**After Task 9:** final whole-branch review (fresh Opus reviewer + finish reviewer already done in Task 7), one fix pass, then ask the author whether to provision and deploy per DEPLOYMENT.md §3. Nothing is deployed before that answer.
