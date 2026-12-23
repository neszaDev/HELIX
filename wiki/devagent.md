# devagent (autonomous development agent)

Sources: `docs/agent/ARCHITECTURE.md` (design, §13 deviations), `docs/agent/A0_PLAN.md`, the code under `devagent/src/devagent/`, and the 2026-12-23 devagent A0 entry in `docs/PROGRESS.md`. Status: A0 and A1 implemented with the mock runtime only (`docs/agent/A1_PLAN.md`). A2 waits on the C3 decision in `docs/agent/ARCHITECTURE.md` §14; A3 is not started.

## What it is

A separate Python 3.12 package in `devagent/` (stdlib-only at runtime, uv with `package = false`). It is not part of the HELIX product: `.dockerignore` keeps it out of images, and its state lives in `.devagent/` (git-ignored). The orchestrator owns the state machine; a model session never decides the next state.

## Commands

Run from `devagent/` with `uv run --offline` (dev deps are installed offline):

| Gate | Command |
|---|---|
| Tests | `uv run --offline pytest -q -p no:randomly` (267 at A0, 329 at A1) |
| Lint / format | `uv run --offline ruff check .` · `uv run --offline ruff format --check .` |
| Types | `uv run --offline mypy` (strict, `src`) |

CLI (the package is not installed, so set `PYTHONPATH=src`): `PYTHONPATH=src uv run --offline python -m devagent --repo .. discover --dry-run`, `... start --runtime mock --script <json>`, then `status`, `stop`, `resume`, `reconcile` (dry run), `approve|reject <id>`, `task add`. Exit codes: 0 COMPLETED/PAUSED/AWAITING_APPROVAL, 3 BLOCKED, 1 FAILED, 2 refused (`cli.py`).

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
| Real HELIX gate config (never run by devagent yet) | `devagent/config.toml` |

## Lessons from A0

- A stop between RED and GREEN left a dirty worktree with no GREEN attempt; sending it to VERIFY blocked the run. Reconcile checks for a GREEN or FIX attempt first (`recovery.py`, `test_reconcile_after_stop_between_red_and_green_continues_implement`).
- A denylist for compose changes missed a bare port mapping. Compose diffs now pass only harmless keys (deviation D4, `policy.py`).
- A commit carries `Devagent-Task` and `Devagent-Audit-Head` trailers, so resume after a kill right after `git commit` finds the commit and does not make a second one (AT-4).
- The audit log is append-only at the application layer (triggers plus hash chain). SQLite files can still be edited by hand; `verify_audit_chain` detects it, nothing prevents it.
- Mock step counters live in memory: a resumed run restarts each script at its first step. Write test scripts so that is harmless.
- Tests need `tests/__init__.py` and `pythonpath = ["src", "."]` so `tests.harness` imports.
- A0's independent review found real holes the 267 tests missed (`docs/agent/ARCHITECTURE.md` §14): a Developer edit to the worktree's `.git` gitfile redirected commits to the main checkout, and shell expansion (`~`, `$HOME`, globs, `--no-index`) let allowlisted commands read outside the worktree. Probe the permission layer with hostile inputs; happy-path tests do not find these.
- Allowlisted test commands run code the Developer wrote with the author's privileges. The command allowlist does not contain that; only a sandbox does (C3, open).
- Discovery reads `discovery_ref` (`HEAD` in the repo config), because the brief is on the devagent branch, not the base. Brief §9 items are split on `;` outside parentheses.
- A crash between two transactions (selection committed, transition not) is the window recovery misses. `DEVAGENT_FAULT=mid_tx:<STATE>` kills inside the transition write to test it.

