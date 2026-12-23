# Dev loop

Sources: `.claude/CLAUDE.md` (commands), `docs/PROGRESS.md`, and failures hit during M6–M9. Commands run from the repo root unless they `cd`.

## Gates

| Gate | Command |
|---|---|
| API | `cd api && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app` (needs Postgres on :5432: `docker compose up -d db`) |
| Web | `pnpm test && pnpm lint && pnpm typecheck && API_ORIGIN=http://localhost:8000 pnpm build`, then `scripts/check_bundle_secrets.sh` |
| Stack | `docker compose up -d --build --wait`, then `scripts/smoke_compose.sh` |
| E2E | `pnpm e2e` against Compose on :3000, after the smoke script has run (it records the showcase the specs expect) |
| Workflows | `actionlint` (Docker image `rhysd/actionlint`; it needs a git repo to run in) |
| Secrets | `gitleaks` over the git history (Docker image `zricethezav/gitleaks`) |
| Design | the impeccable detector over `src/app src/components`; expect `[]` |

API tests recreate their own `helix_test` database, so they can run while e2e uses the main one.

## Traps that cost time

- **Stale containers.** The api and web containers run built images. After a code change, `docker compose up -d --build --wait <service>` before e2e or a CLI run, or you test the old code.
- **Pipes hide exit codes.** `cmd | tail` reports `tail`'s status. Write output to a file, echo `$?`, then read the file.
- **macOS has no `timeout`.** Bound slow calls inside the tool (the Playwright `sql` helper uses a 20 s `execFileSync` timeout after a stalled `docker compose exec psql` hung a run for minutes).
- **Host sleep.** A Mac that sleeps mid-run fails Playwright with `net::ERR_NETWORK_IO_SUSPENDED`; rerun the failed specs, then the full suite for a clean result.
- **Below md, tables stack.** `tbody a` and header cells are hidden on small viewports; select visible links (`v(...)` in `tests/e2e/helpers.ts`).
- **Modal dialogs hide the page from the accessibility tree.** With a Radix dialog or sheet open, `getByRole("heading")` outside it finds nothing; the a11y spec uses `axe(page)` directly for open states.
- **Demo sign-in labels** are "Demo employee" and "Demo admin".
- **`env/.env` is off limits** to agents (it holds secrets); use `env/.env.example` and Compose override files.

## Branch habits

No remote; branches stack and are fast-forwarded into the current milestone branch. Every milestone or fix updates `docs/PROGRESS.md` with real evidence (commands and results), written after the gates pass.
