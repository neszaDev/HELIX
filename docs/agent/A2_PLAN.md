# A2: autonomous engineering with real Claude Code sessions. Implementation plan

Status: written 2026-12-23 under the author's continuous-execution authorization, inside the approved design (`ARCHITECTURE.md` AD-03, AD-04, AD-09, AD-10, §9). Branch `agent-a2`. The container sandbox (§15) is the first part of A2. **T1–T3 are implemented, tested and verified on real Claude sessions (2026-12-24, evidence below).**

**Goal:** the orchestrator drives real, bounded Claude Code sessions (Planner, Developer, Reviewer) on the author's subscription login. Every repository command runs in the sandbox, and every session is checked, recorded and classified.

**Spec:** `ARCHITECTURE.md` §9 (the launch command, streaming, classification, FIX resume, and the verification checklist) and AD-04 (auth preflight, child environment, no `--bare`).

**Out of A2:** the continuous loop and pruning (A3).

## Global constraints

- Subscription login only. Before every session, `claude auth status` must report all of the following; otherwise the session is AUTH_BLOCKED and the task BLOCKED:
  - `loggedIn` is true;
  - `authMethod` is `claude.ai`;
  - `apiProvider` is `firstParty`;
  - `loginExpiresAt` is later than the session deadline.
- `--bare` is never passed, and there is no API-key path. The account email from `auth status` is never stored.
- The child environment is an allowlist: `PATH`, `HOME`, `USER`, `LOGNAME`, `SHELL`, `LANG`, `LC_*`, `TERM` and `TMPDIR`. It never contains `ANTHROPIC_*`, `CLAUDE_CODE_USE_*` (Bedrock or Vertex billing), `AWS_*`, `GOOGLE_*` or any credential-like name.
- Every session is bounded:
  - by `session_timeout_s`, enforced by killing the process group;
  - by `sessions_per_run`;
  - by one transient retry, already in `_session`.
- A usage limit pauses the run: no retry and no wait loop.
- Sessions get no MCP servers (`--strict-mcp-config`) and no user, project or local settings (`--restricted`). Their only settings file is the orchestrator's own, which carries the fail-closed PreToolUse hook.
- Test-first. Tests use a fake `claude` executable: no test spends usage.

## Tasks

### T1. `runtime/claude.py`: `ClaudeCodeRuntime(cfg, store_path, claude="claude")`
- `auth_preflight(deadline) -> str | None`: returns the reason the login is not usable, or None.
- `build_argv(assignment, session_uuid, resume_id) -> list[str]`:
  - always: `-p --output-format stream-json --verbose --restricted --strict-mcp-config`, `--settings <session settings file>`, `--tools`/`--allowedTools` from the role table, `--permission-mode dontAsk --permission-prompts none`, `--json-schema <roles.SCHEMAS[role]>`, `--append-system-prompt-file <roles.prompt_path(role)>`;
  - then either `--session-id <uuid>`, or `--resume <id>` for FIX;
  - the prompt goes on stdin.
- Role tools: Planner none (D16); Developer `Read,Grep,Glob,Edit,Write,Bash`; Reviewer `Read,Grep,Glob,Bash`. Bash is still limited by the hook to `git diff/status/log/show` and `ls` (D15).
- The session settings file, written under the run's artifacts, holds one PreToolUse hook: `python -m devagent hook pretooluse --worktree W --db D --task T`.
- `parse_stream(lines) -> (init, result, events)`. From the `init` event it keeps the tools, MCP servers and plugins; from the `result` event, the subtype, `is_error`, `session_id`, usage and structured output.
- `classify(...) -> SessionStatus`:
  - OK; INVALID_OUTPUT (no or invalid structured output); TIMEOUT; AUTH_BLOCKED;
  - USAGE_LIMIT, only from an explicit limit message. This detection is unverified until a real sample is captured (§9);
  - otherwise ERROR.
- The transcript is the raw stream; the orchestrator redacts it before storing.

### T2. Wiring
- `devagent start --runtime claude` and `resume` build the Claude runtime.
- The developer FIX session resumes the last developer session's external id when one exists, and starts fresh otherwise.
- AT-9 changes: the claude runtime is no longer refused; it is refused only when the auth preflight fails.

### T3. A2 verification on one real trivial task (ARCHITECTURE §9 checklist)
- One task, one run, `tasks_per_run = 1`. Gates run in the sandbox.
- Checks:
  - `authMethod` stays `claude.ai` before and after;
  - the `init` event lists only the role's tools, no MCP servers and no user plugins;
  - a denied command is a deny in both the transcript and `audit_events`;
  - no `ANTHROPIC_*` variable reaches the child (the fake binary in tests prints its environment; the real run is checked through the `init` event and the allowlist code);
  - a usage-limit sample is captured, or its absence is documented.
- If any check fails, A2 stops and reports it.

## Review focus
1. The auth JSON is missing a field or has an unexpected value: the session must be AUTH_BLOCKED, never OK.
2. A stream is cut off with no `result` event: ERROR (retried once) or TIMEOUT, never OK.
3. The structured output is wrong for the role: INVALID_OUTPUT.
4. A FIX resume refers to a session id the CLI rejects: the runtime starts a fresh session once.
5. The process ignores SIGTERM: it is killed by group at the deadline.

## Rulings made during implementation (listed for the author's review)

- **D16 (T2):** the Planner gets no file tools. The orchestrator creates the task worktree only after PLAN and approval, and moving it earlier would change the approved state machine. A Planner in an empty directory with `Read,Grep,Glob` would read nothing. So `planner_context` now carries the candidate files' text from the base branch (`file_contents`, 20 files at most, 8000 characters each). Env files are never read. Cost if wrong: the Planner sees only the files discovery picked.
- **Usage limits (T1):** taken from a real stream-json sample captured on 2026-12-24, one trivial restricted session with no tools. Every session emits `rate_limit_event.rate_limit_info`: `status`, `rateLimitType`, `resetsAt`, `isUsingOverage`, and overage fields. Only `status == "allowed"` without overage counts as allowed. Every other value is USAGE_LIMIT. A sample of a real rejection has not been captured.
- **Expiry margin (T1):** a session needs the login to stay valid for 24 hours past its deadline. This keeps sessions clear of the CLI's expiry prompt, which offers a Console sign-in. With the current login (expires 2027-01-01T12:08Z), sessions stop from 2026-12-31T12:08Z, and the author must `/login` before then.
- **AT-9 (T2):** the A0 test "claude runtime refused" now checks that the runtime is refused when its login preflight fails. The plan asked for this change.
- **D17 (review M5):** Claude Code memory files (`CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md` at any depth, and nested `.claude/`) need an approval that names the path. This applies to writes, plans and the commit-time diff gate. The rule is a separate `MEMORY_FILES` list. The author-approved `PROTECTED` list (Q4) is unchanged.

## Independent review of the Claude runtime (2026-12-24, fresh reviewer, diff `3732746..b8bb73b`)

Verdict FAIL. All findings were fixed with a regression test seen failing first (`devagent/tests/test_review_a2.py`), and each key fix was mutation-checked.

| # | Severity | Finding | Status |
|---|---|---|---|
| C1 | CRITICAL | The hook ran `python -m devagent` with the worktree as its cwd. `-m` puts the cwd first on `sys.path`, so a `json.py` written by the Developer ran as host code and the hook allowed everything. Reproduced by the reviewer. | **Fixed:** `python -P`. A test plants `json.py`, `argparse.py` and `sqlite3/` in the cwd. |
| M2 | MEDIUM | The init check and the overage check ran only after the session had ended. | **Fixed:** the stream is read live, and the process group is killed at the first bad init or rate-limit event. |
| M3 | MEDIUM | The runtime's own resume fallback ran on any ERROR. It was not counted against `sessions_per_run`, and it dropped the first transcript. | **Fixed:** the runtime starts one session per call. The orchestrator's single retry drops `resume_session_id`, so every CLI session is a counted row. |
| M4 | MEDIUM | The hook denied `StructuredOutput`, which would break every session if the CLI hooks that tool. | **Fixed:** allowed. Whether the CLI hooks it is checked in T3. |
| M5 | MEDIUM | `CLAUDE.md` and `AGENTS.md` were writable by the Developer and loaded by the Reviewer. | **Fixed** (D17). |
| M6 | MEDIUM | The hook had no timeout. | **Partly fixed:** an explicit 60 s timeout. How the CLI treats a hook timeout is **unverified**. If it fails open, the permission layer (`dontAsk` with the role allowlist) and the commit-time diff gate still apply. |
| L7 | LOW | Children left after a normal exit survived. | **Fixed:** reading stops at the result event, then the group is killed after a 10 s grace. |
| L8 | LOW | The hook config was not kept as evidence. | **Fixed:** the transcript's first line holds the argv and the settings. |
| L9 | LOW | A refused claude start created `state.db`. | **Fixed:** the runtime is checked before any state is opened. |

The reviewer confirmed these hold:
- hook quoting;
- fail-closed exits for a missing DB, garbage input and a missing interpreter;
- the environment allowlist;
- the auth check, with no email in its messages;
- the stream cannot be spoofed by model text;
- FIX resume is scoped to the current iteration.

The real stream sample contains no account email.

## A2 verification on real tasks (T3, 2026-12-24)

Two real runs used the claude runtime on the author's subscription login (CLI 2.1.331, model `claude-opus-5-5`), each on one trivial task with `tasks_per_run = 1`. Gates ran in the sandbox.

| Run | Task | Sessions (all OK) | Gates | Result |
|---|---|---|---|---|
| `48440db5` | `e906ea97`: add `api/app/core/a2_probe.py` plus a test | planner, developer RED, developer GREEN, reviewer | RED api-new-tests FAIL, then PASS. whitespace, api-pytest, api-ruff, api-format and api-mypy PASS. Web gates SKIPPED (api-only change). | COMPLETED, commit `10f62d0` on the task branch |
| `4ad10421` | `7b77e936`: same shape, after the Reviewer fix `dc92f67` | the same four | the same | COMPLETED; reviewer APPROVED with the diff inline and no denials |

Checklist (ARCHITECTURE §9):
- **`authMethod` stays `claude.ai`:** held. `claude auth status` gave `claude.ai`/`firstParty` before and after both runs.
- **The `init` event lists only the role's tools, no MCP servers and no user plugins:** held. Planner `[StructuredOutput]`; Developer `Bash, Edit, Glob, Grep, Read, StructuredOutput, Write`; Reviewer `Bash, Glob, Grep, Read, StructuredOutput`. `mcp_servers` was empty, and every plugin's `path` was `builtin`. `--bare` was never in the argv.
- **A denied command appears in both the transcript and `audit_events`:** held. The Developer's `pytest --version` was in the result's `permission_denials` and in a `policy_deny` audit row ("command not on the allowlist: pytest"). Chained shell commands and `uv` were denied the same way.
- **No `ANTHROPIC_*` variable reaches the child:** held. The child environment is built from an allowlist (tested with the fake binary). The runtime accepted every session only after the live `init` event reported `apiKeySource` `none`. Note: the stored transcript shows that field as `[REDACTED]`, because the redactor masks key-named fields.
- **Usage-limit sample:** every session's `rate_limit_event` reported `status` `allowed` and `isUsingOverage` false. A real rejection has still not been captured, so detection of one rests on the fail-safe rule (any status other than `allowed` is a limit).

Found by T3 and fixed:
- **M4 confirmed:** the CLI runs PreToolUse hooks on `StructuredOutput` (`policy_allow` rows). Without the review fix, every session would have ended INVALID_OUTPUT.
- **The Reviewer was given artifact paths outside its worktree.** The hook denied the reads, so the first review ran without the diff. Fixed in `dc92f67`: the diff (capped at 60k characters) and the RED log tails are inline. Verified in run `4ad10421`.
- **Developers kept trying to run tests,** which wastes turns. The Developer prompt now says gates run in the sandbox and lists the allowed shell commands.

Reported usage, as the CLI reported it (not billed; subscription): run `48440db5` 0.68 USD, run `4ad10421` 0.54 USD.
