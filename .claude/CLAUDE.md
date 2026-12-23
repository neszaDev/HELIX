# HELIX AI: agent instructions

Read `AGENTS.md` (Next.js 16 rules: consult `node_modules/next/dist/docs/` before writing Next code), `PRODUCT.md`, and `docs/` (PRD, ARCHITECTURE, DATABASE, API, ADR, IMPLEMENTATION_PLAN, PROGRESS) before changing behaviour.

## Layout
- `src/`: Next.js 16 app (App Router, Cache Components on). `api/`: FastAPI service (Python 3.12, uv).
- `docker/` Dockerfiles + db init · `env/.env.example` config reference · `scripts/` dev/ops scripts · `tests/` Playwright e2e · `evals/` datasets.

## Commands
- Whole stack: `docker compose up --build` (smoke: `scripts/smoke_compose.sh`). Local model: `--profile local-llm`.
- API: `cd api && uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run mypy app` (needs Postgres on :5432, e.g. `docker compose up -d db`).
- Web: `pnpm test && pnpm lint && pnpm typecheck && pnpm build`.

## Rules
- $0 infrastructure: no paid APIs, no paid fallback in code, no deploy/provisioning/DNS changes without the author's approval.
- Tenant data: org/user/role come from the session only; a foreign-org ID returns 404, with a test ("check data access" means this).
- The LLM never runs SQL. Tools are allowlisted, validated, permission-checked; writes need human approval.
- Never log secrets or document text. Never fabricate citations or eval numbers.
- TDD: failing test first. Every milestone updates `docs/PROGRESS.md` with real evidence.
- UI follows `.impeccable/surfaces/src-app.md` (Permit to Work) and `docs/DESIGN_BRIEF.md`; never copy the direction contract into shipped code.

## Engineering rules
- Report status as implemented (in the code), tested (a test ran and passed), partially tested, or unverified. Never fabricate results, logs or screenshots; a skipped test is not a pass.
- Never weaken, skip or delete a test to get green. Never hide or swallow an error to make something look like it works.
- Autonomy: decide reversible local choices yourself and record them (PROGRESS or the commit message). Ask first for scope cuts, security changes, money, deploys, DNS, or anything destructive.
- Milestones and features get the full report: request, what was built, files, tests run, actual results, limits, remaining work, evidence. Small fixes: what changed, tests run with results, limits.
- Requirement status lives in the Definition of Done list in `docs/PROGRESS.md`, not a new checklist; a box is checked only with evidence.
- "Production quality" means every gate passes: pytest, ruff, mypy, Vitest, lint, typecheck, build, smoke, e2e.

## Wiki (`wiki/`)
Long-term working memory for agents: what was learned building HELIX, kept apart from the specs in `docs/`.
- Start at `wiki/index.md`; open only the pages the task touches. Code beats wiki: when they disagree, fix the page.
- Ingest: after finishing a change, update the pages it affects (or add one and list it in `index.md`), then append one entry to `wiki/log.md` (`## [YYYY-MM-DD] ingest | <subject>`).
- Query: answer from the wiki first; if the answer took real digging, file it as a page.
- Lint (when asked, or at a milestone): check every page against the code for stale facts, dead paths and contradictions; log it as `lint`.
- Every fact names its source (file, commit, run id, PROGRESS entry). No estimates, no secrets, no document text, no copy of the direction contract. Link to `docs/` instead of repeating it.
