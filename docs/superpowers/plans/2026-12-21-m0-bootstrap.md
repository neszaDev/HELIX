# M0 Bootstrap Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** web, api and db start with one command (`docker compose up --build`); every local quality gate runs green; the CI workflow is defined.

**Architecture:** FastAPI app factory in `api/app/main.py` with settings, JSON request logging with request IDs, RFC 9457 errors, and liveness/readiness endpoints. A Next.js 16 app at the repo root rewrites `/api/*` to the API and renders the API's readiness on `/`. Compose wires `db` (pgvector pg17) → `api` → `web` with health-gated startup.

**Tech Stack:** Python 3.12 (uv), FastAPI 0.168, pydantic-settings, SQLAlchemy 2.1 async + psycopg 3, pytest + anyio + httpx, ruff, mypy · Next.js 16.5, React 19.3, Tailwind 4, Vitest 5, ESLint · Docker Compose, GitHub Actions.

**Spec:** `docs/IMPLEMENTATION_PLAN.md` §M0 (milestone contract), `docs/TECHNICAL_REQUIREMENTS.md` (§1–3, 13–14), `docs/API.md` §1 (request ID, errors) and Health, `docs/DEPLOYMENT.md` §2 (env vars), ADR-0001/0005.

## Global Constraints

- Layout: Next.js at root `src/`; FastAPI in `api/`; `docker/`, `env/`, `scripts/`, `tests/`, `.github/`, `.claude/`, `.vscode/`. No Storybook.
- Base path `/api/v1`. `X-Request-ID` accepted only if it is a valid UUID, otherwise generated; echoed on every response.
- Errors are `application/problem+json` with `type, title, status, code, detail, request_id`.
- `GET /api/v1/health` → `{"status":"ok"}`, no DB access. `GET /api/v1/health/ready` → 200 `{"status":"ok","db":"ok"}`, or 503 with `db:"error"`.
- Logs are JSON, one line per request: `request_id, method, path, status, latency_ms`. No bodies, no secrets.
- `docker compose up --build` needs no cloud account. The Ollama service is behind profile `local-llm`.
- Never commit secrets: `env/.env.example` holds placeholders only; `.env*` (except examples) is gitignored.
- No deploy, no provisioning, no DNS.

## Review Focus

1. **Spoofed or oversized `X-Request-ID`** (log injection like `abc\n{"admin":true}`). Expect it to be replaced by a generated UUID. Test: `test_request_id_rejects_non_uuid` (Task 1).
2. **DB down at readiness.** Expect 503 problem-free JSON `{status:"error", db:"error"}` with no stack trace leaked. Test: `test_ready_503_when_db_unreachable` (Task 1).
3. **Unhandled exception.** Expect a 500 problem+json with request_id and no exception text in the body. Test: `test_unhandled_error_is_problem_without_details` (Task 1).
4. **API not up when web renders `/`.** Expect the page to render an "API unreachable" state, not crash. Test: `getApiHealth` returns `{ok:false}` on network error (Task 2).
5. **Compose started from a clean machine** (no volumes, no images). Expect all three services healthy and the rewrite working. Verification: `scripts/smoke_compose.sh` after `docker compose down -v` (Task 3).

---

### Task 1: API skeleton with health, request IDs and problem errors

**Files:**
- Create: `api/pyproject.toml`, `api/app/__init__.py`, `api/app/main.py`, `api/app/core/__init__.py`, `api/app/core/config.py`, `api/app/core/logging.py`, `api/app/core/errors.py`, `api/app/infrastructure/__init__.py`, `api/app/infrastructure/db.py`, `api/app/modules/__init__.py`, `api/app/modules/health.py`
- Test: `api/tests/conftest.py`, `api/tests/test_health.py`, `api/tests/test_errors.py`
- Also: `.gitignore`, `env/.env.example`

**Interfaces:**
- Produces: `create_app(settings: Settings | None = None) -> FastAPI`; `Settings` (pydantic-settings, env file `env/.env` optional) with every DEPLOYMENT.md §2 variable that has a default; `get_settings() -> Settings` (lru_cache); `get_engine() -> AsyncEngine`; `problem(status: int, code: str, title: str, detail: str | None = None) -> JSONResponse`; `request.state.request_id: str`.

- [ ] **Step 1: Write failing tests**

```python
# api/tests/test_health.py
async def test_health_ok(client):
    r = await client.get("/api/v1/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}

async def test_ready_reports_db(client):          # needs DATABASE_URL to a live Postgres
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 200 and r.json() == {"status": "ok", "db": "ok"}

async def test_ready_503_when_db_unreachable(client_bad_db):
    r = await client_bad_db.get("/api/v1/health/ready")
    assert r.status_code == 503 and r.json() == {"status": "error", "db": "error"}

async def test_request_id_echoed(client):
    rid = "6f1c2b9e-1d4a-4c1e-9a77-0b0c3f2d9e11"
    r = await client.get("/api/v1/health", headers={"X-Request-ID": rid})
    assert r.headers["x-request-id"] == rid

async def test_request_id_rejects_non_uuid(client):
    r = await client.get("/api/v1/health", headers={"X-Request-ID": 'abc\n{"admin":true}'})
    uuid.UUID(r.headers["x-request-id"])   # generated, valid

# api/tests/test_errors.py
async def test_404_is_problem_json(client):
    r = await client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "not_found" and r.json()["request_id"]

async def test_unhandled_error_is_problem_without_details(app_with_boom):
    # route raising RuntimeError("secret-internal")
    r = await app_with_boom.get("/boom")
    assert r.status_code == 500 and r.json()["code"] == "internal_error"
    assert "secret-internal" not in r.text

async def test_access_log_is_json_line(client, caplog): ...  # one record with request_id, method, path, status, latency_ms
```

Fixtures in `conftest.py`: `client` (httpx `AsyncClient` over `ASGITransport(create_app())`), `client_bad_db` (Settings with `database_url` pointing at port 1), `app_with_boom`. All tests use `pytest.mark.anyio` via `anyio_backend = "asyncio"`.

- [ ] **Step 2: Run to verify failure**

Run: `cd api && uv run pytest -q`
Expected: collection errors / failures (`app` package does not exist).

- [ ] **Step 3: Implement** the files above. Readiness opens a connection with a 2 s timeout and runs `SELECT 1`; any exception → 503, logged with its type only. The middleware is pure ASGI or `BaseHTTPMiddleware` and adds the request ID before handlers run, so the error handlers can read it.

- [ ] **Step 4: Verify**

Run: `docker compose up -d db` (or any Postgres with `DATABASE_URL`), then `cd api && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app`
Expected: all tests pass; ruff and mypy report no issues.

- [ ] **Step 5: Commit** `feat(api): app skeleton with health, request ids and problem errors`

### Task 2: Next.js app at root with rewrite and health page

**Files:**
- Create via `create-next-app` (TS, Tailwind, ESLint, App Router, `src/` dir, pnpm), then trim the boilerplate: `package.json`, `next.config.ts`, `tsconfig.json`, `eslint.config.mjs`, `postcss.config.mjs`, `src/app/{layout.tsx,page.tsx,globals.css}`
- Create: `src/lib/health.ts`, `vitest.config.ts`
- Test: `src/lib/health.test.ts`

**Interfaces:**
- Consumes: `GET /api/v1/health/ready` (Task 1).
- Produces: `getApiHealth(fetchImpl?: typeof fetch, origin?: string) -> Promise<{ ok: boolean; db: "ok" | "error" | "unknown" }>`; `next.config.ts` rewrite `/api/:path*` → `${process.env.API_ORIGIN}/api/:path*` when `API_ORIGIN` is set.

- [ ] **Step 1: Write failing test** `src/lib/health.test.ts`: `ok:true, db:"ok"` on 200 `{status:"ok",db:"ok"}`; `ok:false, db:"error"` on 503 `{status:"error",db:"error"}`; `ok:false, db:"unknown"` when fetch throws.
- [ ] **Step 2: Run** `pnpm vitest run` → FAIL (module missing).
- [ ] **Step 3: Implement** `health.ts`. `page.tsx` is a server component (`dynamic = "force-dynamic"`) showing the HELIX AI name and API/DB readiness, with text labels plus a shape (never colour alone). Read `craft-floor.md` before editing the page.
- [ ] **Step 4: Verify** `pnpm vitest run && pnpm lint && pnpm exec tsc --noEmit && pnpm build` → all pass. Record the TypeScript version that `create-next-app` pinned.
- [ ] **Step 5: Commit** `feat(web): next.js app with api rewrite and health page`

### Task 3: Docker Compose from a clean environment

**Files:**
- Create: `docker/api.Dockerfile` (python:3.12-slim, uv, non-root user, `uvicorn app.main:app`), `docker/web.Dockerfile` (node 22 alpine, pnpm, `output: "standalone"`, non-root, `API_ORIGIN` build arg), `docker/db/init.sql` (`CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS citext;`), `docker-compose.yml`, `.dockerignore`, `scripts/smoke_compose.sh`

**Interfaces:**
- Consumes: the Task 1 health endpoints and the Task 2 rewrite.
- Produces: services `db` (healthcheck `pg_isready`), `api` (depends on healthy db; healthcheck on `/api/v1/health`), `web` (depends on healthy api), and `ollama` (profile `local-llm`).

- [ ] **Step 1: Write the smoke script first.** `scripts/smoke_compose.sh` asserts:
  - `curl -fsS localhost:8000/api/v1/health/ready` returns `"db":"ok"`;
  - `curl -fsS localhost:3000/api/v1/health` returns `{"status":"ok"}` (through the rewrite);
  - `curl -fsS localhost:3000/` contains `HELIX`;
  - `psql` in db shows the `vector` and `citext` extensions.
- [ ] **Step 2: Run it** with no stack running → FAIL (connection refused).
- [ ] **Step 3: Implement** the Dockerfiles, Compose file and init SQL.
- [ ] **Step 4: Verify from clean:** `docker compose down -v --remove-orphans && docker compose build --no-cache && docker compose up -d --wait && scripts/smoke_compose.sh` → every assertion passes. Then run `docker compose config --profile local-llm` → valid, with ollama listed.
- [ ] **Step 5: Commit** `feat(infra): docker compose for db, api and web`

### Task 4: CI workflow, editor and agent instructions

**Files:**
- Create: `.github/workflows/ci.yml` (jobs `api`: postgres service `pgvector/pgvector:pg17` + uv + pytest/ruff/mypy; `web`: pnpm + lint/tsc/vitest/build; `compose`: build and run `smoke_compose.sh`; `secrets`: gitleaks; `ci-gate`: needs all), `.vscode/settings.json`, `.vscode/extensions.json`, `.claude/CLAUDE.md` (commands, layout, the rules from Global Constraints)

- [ ] **Step 1:** Write `ci.yml`.
- [ ] **Step 2: Verify the workflow locally.** It must parse as YAML (`python3 -c 'import yaml…'`), and every `run:` command must already have passed in Tasks 1–3. Run gitleaks with Docker (`zricethezav/gitleaks detect`) → no leaks.
- [ ] **Step 3: Commit** `ci: quality gate workflow, editor settings, agent instructions`

Acceptance for M0 (from IMPLEMENTATION_PLAN): Compose comes up from clean with the rewrite working; ruff, mypy, eslint, tsc, `next build`, pytest and vitest are green; the TS version is recorded. The **CI run on GitHub cannot be observed** until a remote exists. PROGRESS.md says so rather than claiming a green CI.
