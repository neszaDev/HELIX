# devagent (autonomous development agent)

Sources: `docs/agent/ARCHITECTURE.md` (design, §13 deviations), `docs/agent/A0_PLAN.md`, the code under `devagent/src/devagent/`, and the 2026-12-23 devagent A0 entry in `docs/PROGRESS.md`. Status: A0 and A1 implemented with the mock runtime only (`docs/agent/A1_PLAN.md`). The container sandbox (C3, `docs/agent/ARCHITECTURE.md` §15) is implemented and reviewed on branch `agent-a2`. The Claude runtime (`docs/agent/A2_PLAN.md`) is implemented and verified on two real tasks. A3 (`loop`, `prune`, `docs/agent/A3_PLAN.md`) is implemented and verified with the mock runtime.

## What it is

A separate Python 3.12 package in `devagent/` (stdlib-only at runtime, uv with `package = false`). It is not part of the HELIX product: `.dockerignore` keeps it out of images, and its state lives in `.devagent/` (git-ignored). The orchestrator owns the state machine; a model session never decides the next state.

## Commands

Run from `devagent/` with `uv run --offline` (dev deps are installed offline):

| Gate | Command |
|---|---|
| Tests | `uv run --offline pytest -q -p no:randomly` (267 at A0, 329 at A1, 430 with the sandbox and three reviews, 519 at A3) |
| Lint / format | `uv run --offline ruff check .` · `uv run --offline ruff format --check .` |
| Types | `uv run --offline mypy` (strict, `src`) |

CLI (the package is not installed, so set `PYTHONPATH=src`): `PYTHONPATH=src uv run --offline python -m devagent --repo .. discover --dry-run`, `... sandbox build` (once per base-branch manifest change), `... start --runtime mock --script <json>`, then `status`, `stop`, `resume`, `reconcile` (dry run), `approve|reject <id>`, `task add`, `loop --runtime R --max-runs N [--no-discover]`, `prune --before YYYY-MM-DD [--apply]`. Exit codes: 0 COMPLETED/PAUSED/AWAITING_APPROVAL, 3 BLOCKED, 1 FAILED, 2 refused (`cli.py`).

## Where things live

| Concern | File |
|---|---|
| States and allowed transitions | `states.py` |
| SQLite schema, hash-chained audit | `store.py` |
| Path, command and diff rules | `policy.py` |
| PreToolUse hook (fails closed) | `hook.py` |
| Worktrees and commits (no merge/push code) | `workspace.py` |
| Gates, PASS/FAIL/SKIPPED/UNVERIFIED | `verify.py` |
| The loop | `orchestrator.py` |
| Lock, reconcile, resume | `recovery.py` |
| Scripted runtime for tests | `runtime/mock.py` |
| Task discovery and Planner context | `tasks.py` |
| Role system prompts | `prompts/*.md` |
| Container sandbox: mounts, preflight, postgres service, reap | `sandbox.py`, `devagent/sandbox/Dockerfile` |
| Real HELIX gate config (run through the sandbox, ARCHITECTURE §15 evidence) | `devagent/config.toml` |

## Lessons from A0

- A stop between RED and GREEN left a dirty worktree with no GREEN attempt; sending it to VERIFY blocked the run. Reconcile checks for a GREEN or FIX attempt first (`recovery.py`, `test_reconcile_after_stop_between_red_and_green_continues_implement`).
- A denylist for compose changes missed a bare port mapping. Compose diffs now pass only harmless keys (deviation D4, `policy.py`).
- A commit carries `Devagent-Task` and `Devagent-Audit-Head` trailers, so resume after a kill right after `git commit` finds the commit and does not make a second one (AT-4).
- The audit log is append-only at the application layer (triggers plus hash chain). SQLite files can still be edited by hand; `verify_audit_chain` detects it, nothing prevents it.
- Mock step counters live in memory: a resumed run restarts each script at its first step. Write test scripts so that is harmless.
- Tests need `tests/__init__.py` and `pythonpath = ["src", "."]` so `tests.harness` imports.
- A0's independent review found real holes the 267 tests missed (`docs/agent/ARCHITECTURE.md` §14): a Developer edit to the worktree's `.git` gitfile redirected commits to the main checkout, and shell expansion (`~`, `$HOME`, globs, `--no-index`) let allowlisted commands read outside the worktree. Probe the permission layer with hostile inputs; happy-path tests do not find these.
- Allowlisted test commands ran code the Developer wrote with the author's privileges. Since C3, gates run only in the container sandbox (ARCHITECTURE §15), and the Developer's allowlist has no test runner (D15).
- Discovery reads `discovery_ref` (`HEAD` in the repo config), so it follows the checkout; the brief has also been on the base branch since merge `e288098`. Brief §9 items are split on `;` outside parentheses.
- A crash between two transactions (selection committed, transition not) is the window recovery misses. `DEVAGENT_FAULT=mid_tx:<STATE>` kills inside the transition write to test it.


## Lessons from the discovery audit (2026-12-24)

- A required gate reported SKIPPED (unsupported) used to count as met, so a task could reach COMPLETED with its web build never run (finding N1, 20 SKIPPED web RED gates in `state.db`). `verify.met` now returns UNVERIFIED for any required gate not run; a gate outside the change class has `required=False`.
- The Planner chose the change class, and the class picked the gates: a plan that said "api" while editing `src/` skipped every web gate. VERIFY now takes the class from the diff paths (`policy.diff_class`); unknown paths make it `mixed`, which needs every gate (`tests/test_n1_gates.py`).
- The `stack-up` gate named `-p helix`, the author's own stack (N2). `load_config` now refuses any compose gate without `-p helix-e2e`; `stack-up` and `smoke` apply only to `mixed` diffs (commit `1fa9bf3`).
- API tests defaulted to `localhost:5432` and drop databases there (N4). See [[dev-loop]] for the `TEST_PG` guard.
- `next build` runs offline in the sandbox (commit `e0db1c3`). The image captures the Google Fonts responses at build time with Next's own parser, URL builder and fetcher, and the build reads them through `NEXT_FONT_GOOGLE_MOCKED_RESPONSES`. Turbopack does not read font files from a local path in that CSS ("request should be cloneable"); it fetches them over HTTP, so `/opt/fonts/with-fonts` serves them on the container's loopback while the gate runs. The emitted woff2 files matched Google's byte for byte.
- The e2e gate is `scripts/e2e_sandbox.sh`: migrate, seed and record the showcase on the throwaway Postgres; then uvicorn, the standalone web build and Playwright, all in one gate container. `tests/e2e/isolation.ts` allows `E2E_TARGET=sandbox` only when `DEVAGENT_SANDBOX=1` (set by the image) and `/.dockerenv` exist, and refuses a host database. `test_a_gate_beside_postgres_cannot_reach_the_developer_stack` probes ports 5432, 8000 and 3000 through every host alias. A plain container reached all three; removing `--internal` made the test fail.
- Worktrees cut from a base without the script get the e2e gate UNVERIFIED from its precheck, never a pass.
- A file in the image tag can never be edited by a task: the image is built from the base branch, so the task's worktree never matches any image (review R-M4). `layout.tsx` is a `build_files` entry (context, not tag); `capture.cjs --check src`, the web-build and e2e precheck, makes a font the image lacks UNVERIFIED.
- RED needs pytest exit 1. Exits 2, 4 and 5 (collection error, usage, no tests) are "FAIL" too, and would let a broken test pass as RED (R-M2).
- A diff touching only `api/` and `src/` is `api+web`, not `mixed`: both gate sets, no infra gates (R-M3).

## Lessons from the sandbox (A2, 2026-12-24)

- A mounted worktree includes its `.git` gitfile. Code in the container repointed it, or planted a nested `.git` with `core.fsmonitor`, and the next *host* git command ran it (review S1, ARCHITECTURE §15).
  - Host git in a worktree now goes only through `Workspaces.host_git()`: a file-only `guard()`, then a pinned `--git-dir`/`--work-tree` with `workspace.SAFE_GIT`.
  - The gitfile is mounted read-only. Any nested `.git` makes the gate UNVERIFIED.
- The macOS host disk is case-insensitive. A read-only mount on `/work/.git` did not cover `/work/.GIT`, which reached the same file, and a gate repointed the gitfile through it (second review R1). Every case alias is now mounted read-only too, and `DockerSandbox.run` compares the gitfile before and after, restores it and reports UNVERIFIED (commit `b8aafc4`).
- A directory with `HEAD`, `objects/` and `refs/` is a git dir to git even without the name `.git`; `git_metadata_in` flags it (R2).
- Host git also reads global and system config, whose filter drivers a planted `.gitattributes` can trigger. Host git in a worktree runs with that config switched off, and the commit identity is read from the main repo and passed explicitly (R3).
- git treats a directory as a git dir when it has a `HEAD` that is a symlink (even a dangling one), or a `commondir` file. An inherited git config variable (set by `git -c`, a hook or an alias that launched devagent) can define filter drivers. Host git therefore runs without any `GIT_*` variable (`policy.host_git_env`), and both kinds of git dir are flagged (third verification V1, V3; commit `6ec8ed3`).
- Docker's error for a missing container is lowercase (`no such object`). A case-sensitive check made every timeout look like a surviving container; the real-Docker timeout test caught it.
- Each boundary test was checked by removing its docker flag. One probe (`touch /etc/x` as a non-root user) passed with `--read-only` removed; it now checks the root mount's `ro` flag.
- Image `VOLUME` declarations win over a tmpfs on a parent path. The pgvector data dir needs its tmpfs on exactly `/var/lib/postgresql/data`, or each run leaves an on-disk volume (S2).
- pnpm 11 reinstalls before `pnpm run` unless `pnpm_config_verify_deps_before_run=false`. The `npm_config_` spelling is ignored (commit `48b1d84`).
- `next/font/google` fetches fonts during `next build`, so `web-build` and `bundle-secrets` could not run offline at first. They were SKIPPED rather than given network; since N8a (commit `e0db1c3`) the image carries the fonts instead (see above).
- Docker Desktop caches bind paths. A directory deleted and recreated at the same path can fail to mount ("bind source path does not exist"), so use a new path.

## Lessons from the Claude runtime (A2, 2026-12-24)

- `python -m` puts the cwd first on `sys.path`. A hook that runs in the worktree must use `python -P`, or a `json.py` written by the Developer runs as host code (review C1, `docs/agent/A2_PLAN.md`).
- The CLI runs PreToolUse hooks on `StructuredOutput` too (seen in run `48440db5`). A hook that denies unknown tools must allow it, or every session ends without output.
- Every stream-json session emits `rate_limit_event.rate_limit_info` with `status`, `resetsAt` and `isUsingOverage` (sample from 2026-12-24). devagent treats any status other than `allowed`, or any overage, as a usage limit.
- `--restricted` confines file tools to the working directory. Inputs that point at files elsewhere (artifacts) are unreadable: pass their text inline (commit `dc92f67`).
- `claude auth status` prints JSON that includes the account email. Read only the checked fields.

## Lessons from the loop (A3, 2026-12-24)

- Never cut the Reviewer's input to fit. A cut diff looks complete to the model. devagent blocks the task when the diff is over `DIFF_CHARS` (review M1, commit `121a6dc`).
- `redact_json_text` is for JSON only. On a patch it removed the leading spaces of context lines (review L6). Use `redact()` for text.
- The append-only audit triggers block a tamper test too. A test that breaks the chain drops `audit_no_update` first (`devagent/tests/test_review_a3.py`).
- Sandbox tests count containers by the shared label. A real loop running beside the suite made three `test_sandbox_docker` tests fail. Run the suite when no loop is running.
