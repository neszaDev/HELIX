# Development

This guide uses the repository's pinned pnpm and uv lockfiles. The simplest complete setup is Docker Compose. It starts PostgreSQL with pgvector, the FastAPI API, and the Next.js frontend.

## Prerequisites

- Git
- Docker Engine or Docker Desktop with the Compose plugin
- Node.js 22 and pnpm 11.9.0 for frontend commands
- Python 3.12 and `uv` for backend commands

The Compose path does not require Node.js or Python installed on the host. Docker downloads the required base images and the API image includes the FastEmbed model so runtime embedding does not fetch model files.

## Checkout and environment

```bash
git clone https://github.com/neszaDev/HELIX.git
cd HELIX
cp env/.env.example env/.env
```

`env/.env` is ignored by Git. Its committed example contains placeholders and local-only defaults. Do not put production credentials in the example file. With the default configuration, the API uses the offline fake model provider and no external API key is needed.

## Start the full application

```bash
docker compose up --build
```

Open `http://localhost:3000`. The API listens on `http://localhost:8000`; PostgreSQL is published on loopback port `5432`. The API container waits for database readiness, applies Alembic migrations, seeds the fictional demo workspace, then starts FastAPI. Use **Demo employee** or **Demo admin** from the sign-in screen.

Stop the stack with `Ctrl+C` in the foreground, or run `docker compose down` in another shell. Do not add `-v` when stopping if you want to preserve the local database volume.

To start the optional local Ollama service, configure `LLM_PROVIDER=ollama` in `env/.env` and run:

```bash
docker compose --profile local-llm up --build
```

Ollama model provisioning is separate; choose and pull a compatible model before selecting it. Groq is optional and requires `LLM_PROVIDER=groq` and a developer-owned `GROQ_API_KEY` in the ignored `env/.env` file.

## Run services directly

You can keep PostgreSQL in Compose and run the API and web development server on the host:

```bash
docker compose up -d db
```

In one terminal:

```bash
cd api
uv sync --frozen
DATABASE_URL=postgresql+psycopg://helix:helix@localhost:5432/helix \
  uv run alembic upgrade head
DATABASE_URL=postgresql+psycopg://helix:helix@localhost:5432/helix \
  uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

In another terminal from the repository root:

```bash
pnpm install --frozen-lockfile
API_ORIGIN=http://localhost:8000 pnpm dev
```

The web development server is at `http://localhost:3000`. The database seed used by Compose is part of the container entrypoint; for direct API runs, create/use a local user or run the supported seed command from `api/` if you need demo fixtures. Do not run seed commands against a shared or production database.

## Tests and quality checks

### Frontend

```bash
pnpm install --frozen-lockfile
pnpm test
pnpm lint
pnpm typecheck
pnpm build
```

Playwright end-to-end tests use the test configuration and local application services:

```bash
pnpm e2e
```

Read `playwright.config.ts` and `tests/e2e/` for required base URL and setup. The E2E configuration is separate from the default production Compose configuration.

### API

```bash
cd api
uv sync --frozen
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy app
```

Some API integration tests require an isolated PostgreSQL database. `api/tests/conftest.py` documents the `TEST_PG` target and refuses the default development database URL. Use a dedicated disposable test database; do not point test commands at a database containing data you need.

### Compose smoke check

With the Compose application running:

```bash
scripts/smoke_compose.sh
```

The repository CI workflow runs the defined quality gates. A green local run does not imply that a GitHub Actions workflow has run.

## Database and migrations

Alembic migration files are in `api/migrations/versions/`. The API container runs `alembic upgrade head` during startup. For a host-run API, run the migration command shown above with the correct database URL. Do not edit an existing migration that has already been applied elsewhere; add a new migration for schema changes and review it before use.

Local PostgreSQL data is held in the Compose `pgdata` named volume. `docker compose down` preserves it. Avoid `docker compose down -v` unless you intentionally want to remove local database data.

## Troubleshooting

- **Port conflict:** Compose publishes web on `127.0.0.1:3000`, API on `127.0.0.1:8000`, and database on `127.0.0.1:5432`. Identify the process/container occupying a port before stopping anything.
- **Web requests fail:** confirm the API health endpoint responds at `http://localhost:8000/api/v1/health` and check that the web `API_ORIGIN` targets the API service from the web container (`http://api:8000`) or `localhost` for host-run development.
- **Database not ready:** inspect `docker compose ps` and `docker compose logs db api`. Wait for the database health check before running migrations or tests.
- **Embedding model issue:** the container image bundles the model. For host-run API development, FastEmbed may need model files available under the configured model cache; the default container workflow avoids a runtime download.
- **Model quota or provider unavailable:** switch back to `LLM_PROVIDER=fake` for offline UI and integration work. Fake answers are deterministic and do not represent real model quality.
- **Unexpected local data:** Compose uses a persistent volume. A normal `docker compose down` leaves it in place; inspect before considering any volume removal.

## Configuration reference

`env/.env.example` lists supported settings and safe local defaults. Important settings include `DATABASE_URL`, `SESSION_SECRET`, `APP_ORIGIN`, `API_ORIGIN`, `LLM_PROVIDER`, `GROQ_API_KEY`, embedding/chunk parameters, and agent limits. Keep all real secrets in ignored local configuration or a secret manager, never in Git or screenshots.
