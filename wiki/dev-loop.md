# Dev loop

Sources: `.claude/CLAUDE.md` (commands), `docs/PROGRESS.md`, and failures hit during M6–M9. Commands run from the repo root unless they `cd`.

## Gates

| Gate | Command |
|---|---|
| API | `cd api && TEST_PG=postgresql+psycopg://helix:helix@localhost:15432 uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app` (Postgres from the `helix-e2e` project: `docker compose -p helix-e2e -f docker-compose.yml -f docker/compose.e2e.yml up -d --wait db`) |
| Web | `pnpm test && pnpm lint && pnpm typecheck && API_ORIGIN=http://localhost:8000 pnpm build`, then `scripts/check_bundle_secrets.sh` |
| Stack | on `helix-e2e` (variables in the header of `docker/compose.e2e.yml`): `docker compose up -d --build --wait`, then `scripts/smoke_compose.sh` with `SMOKE_WEB_URL`/`SMOKE_API_URL` on :13000/:18000 |
| E2E | `pnpm e2e` against the isolated `helix-e2e` stack (`docker/compose.e2e.yml`, web on :13000), after the smoke script has run against it (it records the showcase the specs expect). The header of that file lists the variables. Without them the suite refuses to run (`tests/e2e/isolation.ts`) |
| Workflows | `actionlint` (Docker image `rhysd/actionlint`; it needs a git repo to run in) |
| Secrets | `gitleaks` over the git history (Docker image `zricethezav/gitleaks`) |
| Design | the impeccable detector over `src/app src/components`; expect `[]` |

API tests drop and recreate `helix_test` and `helix_migrate_test`, so they can run while e2e uses the main one. `TEST_PG` is required: `pg_target` in `api/tests/conftest.py` refuses a missing value and loopback `:5432` (the developer's own db) unless `CI=true`, and `recreate_database` refuses any name not ending `_test` (N4, 2026-12-24). The CLAUDE.md command line predates this and lacks `TEST_PG`.

## Traps that cost time

- **Stale containers.** The api and web containers run built images. After a code change, `docker compose up -d --build --wait <service>` before e2e or a CLI run, or you test the old code.
- **Pipes hide exit codes.** `cmd | tail` reports `tail`'s status. Write output to a file, echo `$?`, then read the file.
- **E2E once reached the developer's stack.** The old `sql` helper ran `docker compose exec`, which picks the project of the working directory. A run aimed at a second stack on other ports sent four tests' SQL to the default `helix` database (2026-12-24, PROGRESS). The helper now runs `docker exec` on the db container of the checked `helix-e2e*` project, and global setup refuses a WEB_URL that project does not publish.
- **macOS has no `timeout`.** Bound slow calls inside the tool (the Playwright `sql` helper uses a 20 s `execFileSync` timeout after a stalled `docker compose exec psql` hung a run for minutes).
- **Host sleep.** A Mac that sleeps mid-run fails Playwright with `net::ERR_NETWORK_IO_SUSPENDED`; rerun the failed specs, then the full suite for a clean result.
- **Below md, tables stack.** `tbody a` and header cells are hidden on small viewports; select visible links (`v(...)` in `tests/e2e/helpers.ts`).
- **Modal dialogs hide the page from the accessibility tree.** With a Radix dialog or sheet open, `getByRole("heading")` outside it finds nothing; the a11y spec uses `axe(page)` directly for open states.
- **Demo sign-in labels** are "Demo employee" and "Demo admin".
- **`env/.env` is off limits** to agents (it holds secrets); use `env/.env.example` and Compose override files.

## Branch habits

No remote; branches stack and are fast-forwarded into the current milestone branch. Every milestone or fix updates `docs/PROGRESS.md` with real evidence (commands and results), written after the gates pass.
