# A0: foundation with a mock runtime. Implementation plan

Status: **APPROVED 2026-12-23** (clarifications in ARCHITECTURE §11). Implemented and tested on branch `agent-a0` (mock runtime only); deviations in ARCHITECTURE §13 accepted 2026-12-23.

**Goal:** a mock run can start, persist, stop, restart and resume. Every transition is enforced, every limit is bounded, and every action is audited.

**Spec:** `docs/agent/ARCHITECTURE.md`. Decisions are cited as AD-xx.

**Out of A0:**
- real Claude sessions (A2)
- task discovery and the LLM Planner (A1)
- the continuous loop and pruning (A3)
- real HELIX gate commands as a required step (A0 tests use fake gate commands; the real config ships, but it runs only in an optional smoke test)

## Global constraints

- Python 3.12 through uv, package `devagent/`, with a standard-library-only runtime. Dev dependencies: pytest, ruff, mypy (strict).
- No change to `api/`, `src/`, `docker/`, `tests/`, `docker-compose.yml` or `.github/`. The only edits outside `devagent/` are a `.gitignore` entry for `.devagent/` and a PROGRESS entry.
- No network, no Claude call and no Groq call in any test.
- Git operations in tests run in a temporary repo, never in this repo.
- TDD for every task: the failing test comes first.

## 1. Tasks

### T1. Package skeleton and limits config
- **Files:**
  - `devagent/pyproject.toml`
  - `devagent/config.toml`
  - `devagent/src/devagent/__init__.py`
  - `devagent/src/devagent/config.py`
  - `devagent/tests/test_config.py`
  - `.gitignore` (add `.devagent/`)
- **Produces:** `Limits` with `tasks_per_run=5`, `fix_attempts=3`, `transient_retries=1`, `session_timeout_s=1800`, `task_timeout_s=7200`, `sessions_per_run=40`; `load_config(path) -> Config`.
- **Tests:**
  - `test_defaults_match_architecture`
  - `test_override_from_toml`
  - `test_rejects_non_positive_limit`

### T2. State machine
- **Files:** `states.py`, `tests/test_states.py`
- **Produces:** `State` (the 18 required states), `TRANSITIONS: dict[State, frozenset[State]]` exactly as the table in ARCHITECTURE §5, and `assert_transition(a, b)`, which raises `InvalidTransition`.
- **Tests:**
  - `test_every_table_transition_allowed` (parametrised over the table)
  - `test_unlisted_transitions_rejected` (every pair not in the table)
  - `test_terminal_states_have_no_exits`
  - `test_every_non_terminal_can_pause`

### T3. SQLite store
- **Files:** `store.py`, `tests/test_store.py`
- **Produces:**
  - `Store.open(path)`: WAL, `foreign_keys=ON`, migration to `user_version=1` with the ARCHITECTURE §6 schema
  - repositories: `create_run`, `get_run`, `set_state(run_id, to, reason)` (calls `assert_transition` and appends an audit event in the same transaction), `add_task`, `next_pending_task`, `start_iteration`, `start_attempt`, `record_session`, `record_gate`, `record_finding`, `add_approval`, `decide_approval`, `add_artifact`, `audit(...)`
  - `redact(text) -> str`
- **Tests:**
  - `test_schema_version_1`
  - `test_set_state_rejects_invalid_and_leaves_row_unchanged`
  - `test_set_state_writes_audit_in_same_transaction`
  - `test_audit_events_are_append_only` (UPDATE and DELETE raise)
  - `test_redact_masks_key_like_values`
  - `test_dedupe_key_unique`

### T4. Policy engine
- **Files:** `policy.py`, `tests/test_policy.py`
- **Produces:**
  - `classify(plan) -> Tier`
  - `check_path(worktree, path, op) -> Decision`
  - `check_command(cmd) -> Decision`
  - `diff_gate(changed: list[ChangedFile], created_by_task: set[str]) -> list[Violation]`
  - `PROTECTED` globs from ARCHITECTURE §7
- **Tests:**
  - `test_env_file_read_denied` (`env/.env`, `./env/.env.local`, `../x/env/.env`, symlink to it)
  - `test_path_outside_worktree_denied`
  - `test_protected_path_edit_denied` (each glob)
  - `test_allowlisted_commands_allowed`
  - `test_command_chaining_and_substitution_denied` (`;`, `&&`, `|`, `$(`, backticks)
  - `test_git_push_merge_reset_commit_denied`
  - `test_plan_with_dependency_install_is_ask_first`
  - `test_plan_with_deploy_is_never`
  - `test_diff_gate_rejects_deleting_preexisting_file`
  - `test_diff_gate_rejects_env_and_protected_changes`

### T5. PreToolUse hook entry point
- **Files:** `hook.py`, `tests/test_hook.py`
- **Produces:** `devagent hook pretooluse --worktree <p> --db <p>`. It reads Claude's hook JSON (`tool_name`, `tool_input`) from stdin and calls policy. On deny it exits 2 with the reason on stderr. It audits every decision.
- **Tests:**
  - `test_hook_denies_env_read_exit_2`
  - `test_hook_allows_in_worktree_edit_exit_0`
  - `test_hook_audits_decision`
  - `test_hook_malformed_input_denies` (fail closed)

### T6. Workspace manager (real git, in a temp repo)
- **Files:** `workspace.py`, `tests/test_workspace.py` (fixture: `git init` in `tmp_path` with one commit)
- **Produces:**
  - `create(task_id, slug, base) -> Workspace(path, branch, base_sha)`, which is idempotent: an existing matching worktree is reused
  - `changed_files(ws) -> list[ChangedFile]`
  - `commit(ws, message, task_id) -> sha`, which adds the trailer `Devagent-Task: <id>` and is idempotent when that commit already exists
  - `inspect(ws) -> WorkspaceState`
  - no merge, push or delete functions exist
- **Tests:**
  - `test_create_makes_branch_and_worktree_outside_repo`
  - `test_create_is_idempotent`
  - `test_commit_adds_trailer_and_is_idempotent`
  - `test_changed_files_reports_added_modified_deleted`
  - `test_module_exposes_no_merge_push_delete` (asserts the public API)

### T7. Verification runner
- **Files:** `verify.py`, `tests/test_verify.py`
- **Produces:** `run_gates(ws, gates: list[Gate], expect, log_dir, timeout_s) -> list[GateResult]`. Per gate: PASS or FAIL by exit code against `expect`. A missing executable or an infrastructure precheck failure gives UNVERIFIED. A gate not required for the change class gives SKIPPED with a reason. It kills the process group on timeout. `required_pass(results) -> bool`, where SKIPPED and UNVERIFIED are never PASS.
- **Tests:**
  - `test_exit_0_is_pass`
  - `test_expect_fail_inverts`
  - `test_missing_binary_is_unverified`
  - `test_timeout_is_fail_and_kills_children`
  - `test_skipped_never_counts_as_pass`
  - `test_log_written_and_tail_bounded`

### T8. Runtime protocol and MockRuntime
- **Files:** `runtime/base.py`, `runtime/mock.py`, `roles.py` (schemas only), `tests/test_mock_runtime.py`
- **Produces:**
  - `Assignment(role, phase, task_id, worktree, inputs)`
  - `SessionResult(status, output: dict, external_session_id, usage)`
  - `Runtime.run(a) -> SessionResult`
  - `MockRuntime(script)`, which supports: return outputs per role and phase, apply file edits in the worktree, sleep, raise, return `USAGE_LIMIT`, and return invalid JSON
  - role output JSON Schemas from ARCHITECTURE §8, plus `validate(role, output)`
- **Tests:**
  - `test_mock_returns_scripted_output`
  - `test_mock_applies_edits_inside_worktree_only`
  - `test_invalid_output_detected_by_validate`
  - `test_usage_limit_status`

### T9. Orchestrator loop
- **Files:** `orchestrator.py`, `tests/test_orchestrator.py`
- **Produces:**
  - `Orchestrator(store, runtime, workspace, verify, policy, config).step(run_id) -> State`, which runs one handler and persists
  - `.run(run_id)`, which loops `step` until a halted or terminal state, checks `stop_requested` between steps, and updates the heartbeat
  - one handler per state, as in ARCHITECTURE §5: RED requires the tests to fail, GREEN requires the gates to pass, plus the fix loop and the review gate (CRITICAL/HIGH force CHANGES_REQUIRED)
  - RECORD writes a run report artifact in A0; PROGRESS and the wiki are edited in A1+
- **Tests:**
  - `test_happy_path_one_task_reaches_completed`
  - `test_fix_loop_bounded_by_limit`
  - `test_red_that_passes_blocks_task`
  - `test_review_high_finding_forces_fix`
  - `test_ask_first_task_halts_awaiting_approval`
  - `test_never_task_blocks`
  - `test_task_limit_completes_run`
  - `test_usage_limit_pauses_without_retry`
  - `test_invalid_output_retried_once_then_blocks`
  - `test_stop_requested_pauses_at_next_step`
  - `test_unverified_gate_blocks`

### T10. Crash recovery and run lock
- **Files:** `recovery.py`, `tests/test_recovery.py`
- **Produces:**
  - `acquire_lock(path) -> Lock`, which refuses when a live PID holds the lock and takes it over when the PID is dead
  - `reconcile(store, run_id, workspace) -> ReconcileReport`, which compares the stored attempt (branch, `head_sha`, worktree path) with git:
    - a missing worktree whose branch still exists: recreate it
    - commit trailer found while the state is COMMIT: advance
    - uncommitted changes in IMPLEMENT/FIX: keep them and re-enter VERIFY
    - anything else: BLOCKED with the reason
- **Tests:**
  - `test_live_lock_refused`
  - `test_stale_lock_taken_over`
  - `test_reconcile_recreates_missing_worktree`
  - `test_reconcile_commit_already_made_advances`
  - `test_reconcile_dirty_worktree_reverifies`
  - `test_reconcile_unknown_divergence_blocks`

### T11. CLI and the end-to-end acceptance run
- **Files:** `cli.py`, `tests/fixtures/mock_script.json`, `tests/test_cli_e2e.py`
- **Produces:**
  - `devagent start --runtime mock [--script f] [--base b]`
  - `devagent stop` (sets `stop_requested`)
  - `devagent resume [run_id]` (lock, then reconcile, then continue)
  - `devagent status [--json]`
  - `devagent approve|reject <approval_id> [--note]`
  - `devagent task add --title --body`
  - `devagent reconcile`
  - `--runtime claude` exits 2 with "not available until A2"
- **Tests:** §3 below.

### T12. Record
- Add a PROGRESS entry with the real commands and results, plus a wiki page `wiki/devagent.md` listed in `wiki/index.md`, and a `wiki/log.md` entry.

## 2. Review Focus (input classes the task tests may miss)

1. **`kill -9` during a SQLite write.** The WAL must leave the last committed state, and resume must not double-commit.
2. **The base branch moving while a run is paused.** Reconcile must detect a base-SHA change and record it, not rebase silently.
3. **Paths with spaces or unicode in the worktree path.** Every subprocess call passes argv lists, never a shell string.
4. **A hook invoked with a relative path that escapes through `..` or a symlink.** Policy resolves real paths before checking them.
5. **Two `devagent start` calls racing.** Exactly one gets the lock.

## 3. Exact A0 acceptance tests

All of these run with `cd devagent && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src`. A0 is accepted only when they all pass and the existing HELIX gates are unchanged (`cd api && uv run pytest -q`, `pnpm test`).

| ID | Test | Asserts |
|---|---|---|
| AT-1 | `test_cli_e2e::test_start_persists_run` | `devagent start --runtime mock` with 2 queued tasks. After the first COMMIT, `state.db` holds 1 run, 2 tasks, ≥1 iteration, attempts, gate rows, a commit on `agent/<id>-…` with the `Devagent-Task` trailer, and a transition audit row for every state change. |
| AT-2 | `test_cli_e2e::test_stop_then_resume_completes` | Start in a subprocess. The script sleeps in IMPLEMENT of task 2. `devagent stop` makes the run PAUSED with `resume_state=IMPLEMENT`, and the process exits 0. `devagent resume` reaches COMPLETED. Both tasks are DONE, with exactly 2 agent commits and no duplicate. |
| AT-3 | `test_cli_e2e::test_kill_9_then_resume_completes` | Start in a subprocess. SIGKILL it during GREEN of task 1. `devagent status` reports the stale lock. `devagent resume` takes over the lock, reconciles (a `recovery` audit event), re-enters VERIFY, and reaches COMPLETED with exactly 2 agent commits. |
| AT-4 | `test_cli_e2e::test_kill_9_after_commit_before_checkpoint` | Fault injection kills the process right after `git commit` and before the state write. Resume detects the trailer and advances without a second commit. |
| AT-5 | `test_cli_e2e::test_approval_halt_and_resume` | A task the plan marks ASK_FIRST halts with an `approvals` row PENDING. `devagent approve <id>` then `resume` completes. `reject` instead makes the task SKIPPED with no commit. |
| AT-6 | `test_cli_e2e::test_invalid_transition_rejected` | A direct `Store.set_state(run, IDLE → COMMIT)` raises, the row is unchanged, and a FAILED-transition audit is written. |
| AT-7 | `test_cli_e2e::test_limits_bound_the_run` | With 7 queued tasks and `tasks_per_run=5`: 5 are DONE, 2 are PENDING, and the run is COMPLETED. With a gate that always fails, there are exactly 3 FIX attempts, then BLOCKED. |
| AT-8 | `test_cli_e2e::test_no_secrets_in_db` | The mock outputs an `sk-…`-like string and a gate log contains `GROQ_API_KEY=abc`. After the run, `grep` over the `state.db` dump finds neither raw value. |
| AT-9 | `test_cli_e2e::test_claude_runtime_refused_in_a0` | `devagent start --runtime claude` exits 2 with the "not available until A2" message and creates no run row. |
| AT-10 | `test_cli_e2e::test_protected_path_change_blocks_commit` | The mock Developer edits `.claude/settings.json` in its worktree. The diff gate makes the task BLOCKED, no commit is made, and a `policy_deny` audit row exists. |

Each AT runs against a temp git repo created by a fixture, with fake gate commands (`true`, `false`, `sleep`) set in a test config. None touches this repository's branches, Docker or the network.

Optional manual smoke (not an acceptance gate): run `devagent start --runtime mock` against this repo's real `config.toml` gates, on a throwaway branch. It shows the real gate commands run from a worktree. Its result is recorded as evidence in PROGRESS.

## 4. Estimate of the change

- New: about 11 modules under `devagent/src/devagent/` and 11 test files.
- Edited: `.gitignore`, `docs/PROGRESS.md`, `wiki/index.md`, `wiki/log.md`, plus the new `wiki/devagent.md`.
- No product code changes.
