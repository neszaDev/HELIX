# HELIX AI — Progress Log

Each entry records completed work, pending work, test results, known issues, decisions and next actions. A ticked box means verified work, never planned work.

## 2026-12-21 · Phase A–C: discovery, planning, design direction

**Completed**
- Repo inspected: empty folder; `git init` (branch `main`, no commits yet).
- Impeccable init interview: support-agent persona, a fictional construction-materials retailer, agent transparency as the lead proof, code-first build path. → `PRODUCT.md`, `.impeccable/config.json`.
- Repo layout decided by the author: Next.js at root `src/` plus `api/`, no Storybook.
- Visual direction chosen on the decision page: **Permit to Work** (seed 4a097bd0) → `.impeccable/surfaces/src-app.md`.
- Free-tier research with official sources → `docs/FREE_TIER_RESEARCH.md`.
- Hosting decided by the author: Vercel Services (Beta) primary, Render fallback. Quota policy: cap plus replay of recorded runs.
- Docs written: PRD, TECHNICAL_REQUIREMENTS, ADR (0001–0009), ARCHITECTURE, DATABASE, API, APP_FLOW, DESIGN_BRIEF, DEPLOYMENT, IMPLEMENTATION_PLAN.
- Dependency versions checked on npm and PyPI (TECHNICAL_REQUIREMENTS §1).

**Pending:** M0–M9 (IMPLEMENTATION_PLAN.md). Author review of the docs.

**Tests:** none yet (no code).

**Known issues / open questions**
- Groq free limits are UNVERIFIED by plan (100 RPD/model shown); confirm in the console after signup.
- Vercel Services is Beta; the exact `vercel.json` Services schema is to be confirmed at deploy time.
- ~~TypeScript 7.x vs Next 16.5 compatibility is to be checked at M0.~~ Resolved in M0: TS 5.9.3 (framework pin).
- bge-small's 512-token window vs the 700-token chunk spec; the M3 eval decides.
- Fictional company name not chosen yet (it must not match a real business).
- Custom domain not chosen (Cloudflare DNS).

**Decisions:** see `docs/ADR.md`.

**Next actions:** author reviews the docs → M0 bootstrap.

## 2026-12-21 · M0 Bootstrap (branch `m0-bootstrap`, commits d70deaa..1312f72)

Plan: `docs/superpowers/plans/2026-12-21-m0-bootstrap.md` (executed inline, TDD per task).

**Completed**
- `api/`: FastAPI app factory, settings (DEPLOYMENT.md §2 names), JSON access log with `X-Request-ID` (client value only if it is a UUID), RFC 9457 problem errors (exception text never reaches the response or the logs; `Allow`/`Retry-After` headers preserved), Swagger only when `API_DOCS=true`, secrets typed `SecretStr`, `GET /api/v1/health` and `/health/ready` (DB `SELECT 1`, 2 s connect timeout, `pool_pre_ping`).
- Web: Next.js 16.5.3 at the root (Cache Components), `/api/*` rewrite to `API_ORIGIN` (build time), standalone output, Permit-to-Work tokens, Overpass fonts, and a status page that shows API and DB readiness by shape plus label.
- Compose: `db` (pgvector pg17 with `vector` and `citext` via init SQL), `api`, `web` (both non-root), health-gated startup, every port bound to 127.0.0.1, root `.env*` excluded from the build context; `ollama` behind profile `local-llm`.
- CI: `.github/workflows/ci.yml` (api, web, compose smoke, gitleaks, `ci-gate`). Plus `.vscode/` and `.claude/CLAUDE.md`.

**Test results (this session, real output)**

| Gate | Command | Result |
|---|---|---|
| API tests | `cd api && uv run pytest` | 17 passed |
| API lint and format | `uv run ruff check .` / `ruff format --check .` | All checks passed / 15 files already formatted |
| API types | `uv run mypy app` (strict) | Success: no issues found in 10 source files |
| Web unit | `pnpm test` | 4 passed |
| Web lint and types | `pnpm lint`, `pnpm typecheck` | pass (tsc 5.9.3) |
| Web build | `API_ORIGIN=http://localhost:8000 pnpm build` | ✓ Compiled; `/` partially prerendered |
| Clean Compose | `docker compose down -v --remove-orphans && docker compose build --no-cache && docker compose up -d --wait` | db, api, web all Healthy |
| Compose smoke | `scripts/smoke_compose.sh` | SMOKE PASSED after the review fixes, on a fresh `--no-cache` build (ports on 127.0.0.1, `.env*` excluded from context, readiness `db:ok`, rewrite `/api/v1/health` through :3000, page shows "Ready", extensions `citext,plpgsql,vector`) |
| Workflow lint | `rhysd/actionlint` (Docker) | exit 0, no findings |
| Secrets | `gitleaks git` (history) | no leaks found |

**Final review:** a fresh reviewer (opus) gave "merge with fixes", with 0 Critical findings. 7 fixes were applied, each RED→GREEN: canonical-only request IDs; exception text kept out of the logs; error headers preserved; settings completed; Swagger gated; ports on loopback; `.env*` excluded from the image. 5 minors were deferred (ledger).

**Not verified:** the GitHub Actions run itself. There is no remote yet; every job's commands passed locally.

**Known issues / notes**
- TypeScript stays 5.9.3 (the `create-next-app` 16.5.3 pin); TS 7 was not adopted.
- The `gitleaks dir` working-tree scan flags Next's per-build preview keys in gitignored `.next/`. Nothing is committed.
- `vercel.json` was deferred to M9 (Services schema UNVERIFIED; no deploy allowed now).
- `/health/ready` reports `db` only; `migrations` arrives in M1, `provider` in M4.

**M0 acceptance status:** every criterion verified locally **except** "CI gate is green", which needs a GitHub remote and a push (outward-facing; awaiting the author's decision). M1 has not started.

**Next actions:** the author decides on the GitHub remote, then the CI run, then M1.

## Definition of Done (master prompt §11)

- [x] Product documentation exists (`PRODUCT.md`, `docs/PRD.md`)
- [x] Technical requirements exist
- [x] Application flows are documented
- [x] Design brief exists
- [x] Architecture is documented
- [ ] Database schema and migrations work (designed, not built)
- [x] API documentation exists (design; OpenAPI generated at M0+)
- [ ] Authentication works
- [ ] Document upload works
- [ ] Ingestion pipeline works
- [ ] Vector retrieval works
- [ ] RAG chat works with real citations
- [ ] Agent executes authorized tools
- [ ] Human approval works
- [ ] Agent traces are persisted
- [ ] Evaluation dataset runs successfully
- [ ] Frontend is fully integrated
- [ ] Tests pass
- [ ] Production builds succeed
- [ ] Docker Compose works locally
- [x] Deployment instructions are complete (runbook written; not executed)
- [x] Custom domain configuration is documented
- [ ] README is recruiter-ready
