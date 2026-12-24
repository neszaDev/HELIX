# HELIX autonomous development agent: architecture

Status: **APPROVED by the author on 2026-12-23, with the clarifications recorded in §11 (Decisions).** A0 is implemented and tested on branch `agent-a0` with the mock runtime only (evidence: `docs/PROGRESS.md`, 2026-12-23 devagent A0). The deviations in §13 were accepted by the author on 2026-12-23. A1 is implemented and tested on branch `agent-a1` (mock runtime only). C3 is decided (§15): the container sandbox is implemented, tested and independently verified three times on branch `agent-a2`. The Claude runtime (A2 T1–T3) is implemented, reviewed and verified on two real tasks (`docs/agent/A2_PLAN.md`). A3 (the bounded loop and `prune`) is implemented, reviewed and verified with the mock runtime (`docs/agent/A3_PLAN.md`).

Scope: a supervised autonomous development agent (Mode B) that works on the HELIX repository one task at a time. It is a development tool. It is not part of the HELIX product and it ships in no product image.

Source documents: `docs/AGENT_LOOP_BRIEF.md` (workflow, tiers, gates, backlog), `.claude/CLAUDE.md` (rules), `docs/PROGRESS.md` (requirement status), `wiki/` (learned facts).

---

## 1. Current repository state (read-only inspection, 2026-12-23)

| Fact | Value | Source |
|---|---|---|
| Branch / HEAD | `m9-deploy-readiness` at `8646956` | `git log` |
| Branches | 11 local, stacked milestone branches; no remote | `git branch`, `git remote -v` |
| Worktrees | the main checkout only | `git worktree list` |
| Working tree | one untracked file, `docs/AGENT_LOOP_BRIEF.md` | `git status` |
| Milestones | M0–M9 accepted on local evidence | `docs/PROGRESS.md` |
| Open Definition of Done items | 1 of the list: "Evaluation dataset runs successfully" (blocked on free Groq quota and the author's go-ahead) | `docs/PROGRESS.md:639` |
| Last verified gates | pytest 258, Vitest 185, Playwright 33/33, smoke, ruff, mypy, lint, typecheck, build, bundle scan, gitleaks, actionlint | PROGRESS entries after `bf849ab` |
| Code markers | 0 `TODO`/`FIXME` in `api/app`, `src`, `scripts`; 4 `shortcut:` comments | grep |
| Stack | Next.js 16 (pnpm 11.9.0, `pnpm-lock.yaml`), FastAPI on Python 3.12 (uv, `api/uv.lock`), Postgres 17 + pgvector, Docker Compose project `helix` | `package.json`, `docker-compose.yml` |
| Compose secrets | `api` reads `env/.env` with `required: false`, so Compose runs where the file is absent | `docker-compose.yml:26-28` |
| Fixed ports | 3000 (web), 8000 (api), 5432 (db), one more | `docker-compose.yml` |
| Claude Code config in repo | `.claude/CLAUDE.md` only: no `settings.json`, no `agents/`, no hooks | `ls .claude` |
| Host tools | Claude Code 2.1.331, `uv`, `sqlite3`, host `python3` 3.14 (uv supplies 3.12) | `which`, `--version` |
| Claude auth | `authMethod: claude.ai` (subscription), first-party, login expires **2027-01-01** | `claude auth status` |
| CI | `.github/workflows/{ci,deploy,eval,maintenance}.yml` (no remote, so never run there) | `ls` |

Relevant CLI facts (from `claude --help`, 2.1.331):
- `-p/--print` with `--output-format json|stream-json` is the headless mode. `--resume <id>` and `--session-id <uuid>` resume and name sessions.
- `--bare` reads only `ANTHROPIC_API_KEY` or `apiKeyHelper` and never OAuth. **It would switch to API billing, so the design must not use it.**
- The design uses these flags: `--setting-sources`, `--settings <file>`, `--tools`, `--allowedTools`, `--disallowedTools`, `--permission-mode` (choices include `dontAsk` and `plan`), `--permission-prompts none` (prompts are auto-denied), `--json-schema`, `--strict-mcp-config`, `--append-system-prompt-file`, `--agents`, `--no-session-persistence`, `--max-budget-usd`.
- No `--max-turns` flag is listed. Turn limits are therefore enforced by a wall-clock timeout in the orchestrator.

---

## 2. Source-of-truth analysis

| Question | Authority | The agent's use |
|---|---|---|
| What is required, and is it done? | `docs/PROGRESS.md` Definition of Done | Read only. The agent may tick a box only through a RECORD step that cites evidence. It never adds requirements. |
| What is the product? | `docs/PRD.md`, `PRODUCT.md`, `docs/TECHNICAL_REQUIREMENTS.md` | Read only. A change to these documents is a scope change, which is ASK_FIRST. |
| How is it built? | `docs/ARCHITECTURE.md`, `docs/ADR.md`, `docs/DATABASE.md`, `docs/API.md` | Read. The agent edits them only as part of a task that changes behaviour. |
| How do we work? | `.claude/CLAUDE.md`, `docs/AGENT_LOOP_BRIEF.md` | Read. Both are protected paths (§7): the agent cannot change its own rules. |
| What did we learn? | `wiki/` | Read, and update in RECORD (ingest + `wiki/log.md`). When the code and the wiki disagree, the code wins. |
| Open work | brief §9, PROGRESS "Deferred minors", `shortcut:` comments, `git log` | Task discovery inputs (A1). |
| Runtime state of the agent | `.devagent/state.db` (SQLite, git-ignored) | Operational state only: runs, attempts, approvals, evidence. **Never** requirement status. |

Conflicts found:
- The brief is untracked. It must be committed before the agent treats it as a source; see Q1 in §11.
- The brief records the Groq agent eval as the next action. That action spends the shared quota, so it is ASK_FIRST. The agent can never select it on its own.
- PROGRESS deferred minors are partly stale ("several were fixed later", brief §9). The Planner must verify each one against the code before proposing work on it.

---

## 3. Architecture decision records

ADR numbering continues in this folder as `AD-xx`. These records do not change `docs/ADR.md`.

**AD-01: Orchestrator in Python 3.12, separate package `devagent/` at the repo root.** It has its own `pyproject.toml` and `uv.lock`. Dependencies: the standard library at runtime (sqlite3, subprocess, json, argparse); pytest, ruff and mypy for development. It is outside `api/`, so it never enters the product image or the product test suite. *Rejected:* adding it to `api/`, which would couple it to the product's dependencies and CI.

**AD-02: The orchestrator, not the LLM, owns control flow.** Transitions, limits, permission tiers, verification verdicts and commits are Python decisions. Claude sessions are workers. Each one receives one bounded assignment and returns a structured result, which the orchestrator validates.

**AD-03: Runtime adapter interface with a mock first.** `Runtime.run(assignment) -> SessionResult`. A0 ships `MockRuntime`, which is scripted and deterministic. A2 adds `ClaudeCodeRuntime`, a subprocess around `claude -p --output-format stream-json`. Without working subscription auth the agent stays on the mock and records the blocker. It never fakes a Claude success.

**AD-04: Subscription auth only, with no silent API billing.**
- Before every session, the adapter runs `claude auth status`. It requires `authMethod == "claude.ai"`, `apiProvider == "firstParty"`, and a `loginExpiresAt` later than the session deadline. Otherwise the task goes to BLOCKED with "subscription auth unavailable".
- The child environment is an allowlist. `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `GROQ_API_KEY` and every other `*_KEY`/`*_TOKEN` are removed.
- `--bare` is never used.

**AD-05: SQLite for runtime state** at `.devagent/state.db`, in WAL mode with foreign keys on. The schema is versioned through `PRAGMA user_version` and forward-only migrations in code. HELIX Postgres is untouched.

**AD-06: One task at a time, in one git worktree per task, outside the repo.**
- Worktree path: `../Customer_support.worktrees/<task-id>`.
- Branch: `agent/<task-id>-<slug>`, cut from the configured base branch (default: the current milestone branch).
- Worktrees go outside the repo because root-level tooling (ESLint, Vitest, `tsc`) would otherwise scan a nested `.worktrees/` folder.
- No parallelism. A run lock (`.devagent/run.lock`, holding the PID) prevents a second orchestrator.

**AD-07: Verification is deterministic and run by the orchestrator.** The gate commands come from a config file that mirrors brief §6. Each gate result is PASS, FAIL, SKIPPED (with a reason) or UNVERIFIED (the gate could not run, for example because Docker is down). A task commits only when every gate required for its change class is PASS. SKIPPED and UNVERIFIED are never treated as PASS.

**AD-08: TDD is enforced mechanically.**
- IMPLEMENT has two phases. In RED, the Developer writes tests only, and the orchestrator runs those tests and requires them to fail. In GREEN, the Developer implements, and the orchestrator requires them to pass.
- A task the Planner marks `no_test_reason` (docs-only, for example) skips RED. The reason is recorded and shown to the Reviewer.

**AD-09: Defense in depth for permissions.** There are five layers, each of which can block on its own:
1. The Python policy engine: tier classification, and a diff gate before commit.
2. Claude Code flags: `--tools`, `--allowedTools`/`--disallowedTools`, `--permission-mode dontAsk` and `--permission-prompts none`, so anything not allowlisted is denied.
3. A PreToolUse hook: a command that calls the same policy engine. It sits in an orchestrator-owned settings file outside the worktree, passed with `--settings`.
4. The isolated worktree.
5. An append-only audit log.

**AD-10: Isolation from the author's personal Claude setup.** Headless sessions run with `--setting-sources project` (user-level hooks and plugins such as caveman, ponytail, superpowers and agent-flow are not loaded), `--strict-mcp-config` with an empty MCP config, and the orchestrator's `--settings` file. Whether user-level plugins are fully excluded this way is **unverified**; it is checked in A2 from the stream-json `init` event (§9).

**AD-11: Bounded everything, as configurable defaults.**

| Limit | Default |
|---|---|
| Tasks per run | 5 |
| Fix attempts per task | 3 |
| Transient retries per session | 1 |
| Session timeout | 30 min |
| Task timeout | 120 min |
| Sessions per run | 40 |

These are read from `devagent/config.toml` and shown in `devagent status`. There are no infinite loops.

**AD-12: The agent never merges, pushes, deletes branches or runs real-model evals.** It commits only on its own work branch. Integration is a human command, outside the agent.

---

## 4. Component architecture

```
devagent/
  pyproject.toml, uv.lock, config.toml          # limits, gates, base branch, paths
  src/devagent/
    cli.py           # devagent start|stop|resume|status|approve|reject|task add|reconcile
    orchestrator.py  # the loop: load run, dispatch state handler, persist, repeat
    states.py        # State enum, TRANSITIONS table, assert_transition()
    store.py         # SQLite: schema, migrations, repositories, audit append
    policy.py        # tier classification, path/command rules, diff gate
    hook.py          # `devagent hook pretooluse`: stdin JSON -> policy -> allow/deny
    workspace.py     # git worktree/branch create, inspect, diff, commit (subprocess git)
    verify.py        # gate runner: command, timeout, exit code, log file, verdict
    runtime/
      base.py        # Runtime protocol, Assignment, SessionResult
      mock.py        # MockRuntime: scripted results, optional file edits, failure injection
      claude.py      # ClaudeCodeRuntime (A2)
    roles.py         # Planner/Developer/QA/Reviewer: prompts, tool sets, output schemas
    tasks.py         # task sources (A0: manual queue; A1: discovery)
    recovery.py      # reconcile SQLite with git + worktrees after a crash
  tests/
.devagent/            # git-ignored: state.db, run.lock, artifacts/<run>/<task>/...
```

Data flow for one task: the orchestrator reads the task from `store`, then:
1. `roles.Planner` produces the plan JSON through `runtime`.
2. `policy` classifies the plan's tier.
3. `workspace` creates the worktree.
4. `roles.Developer` RED runs through `runtime`, then `verify` (expects FAIL). GREEN runs through `runtime`, then `verify` (expects PASS).
5. `roles.Reviewer` produces findings JSON through `runtime`.
6. The `policy` diff gate checks the change.
7. `workspace.commit`.
8. `store` records the result.

Every step writes `audit_events`.

---

## 5. State machine

### Run states

| From | Event | To |
|---|---|---|
| IDLE | start | ORIENT |
| ORIENT | tree clean, preflight ok | SELECT_TASK |
| ORIENT | dirty tree, lock held, preflight fails | BLOCKED |
| SELECT_TASK | task picked | PLAN |
| SELECT_TASK | queue empty or task limit reached | COMPLETED |
| PLAN | valid plan | APPROVAL_CHECK |
| PLAN | invalid output after 1 retry | BLOCKED |
| APPROVAL_CHECK | tier DO_FREELY | CREATE_WORKSPACE |
| APPROVAL_CHECK | tier ASK_FIRST, no approval yet | AWAITING_APPROVAL |
| APPROVAL_CHECK | tier NEVER | BLOCKED |
| AWAITING_APPROVAL | approved | APPROVAL_CHECK |
| AWAITING_APPROVAL | rejected (task becomes SKIPPED) | NEXT_ITERATION |
| CREATE_WORKSPACE | worktree ready | IMPLEMENT |
| CREATE_WORKSPACE | git error | FAILED |
| IMPLEMENT | RED confirmed, then GREEN done | VERIFY |
| IMPLEMENT | RED did not fail, or the agent reports blocked | BLOCKED |
| VERIFY | all required gates PASS | REVIEW |
| VERIFY | a gate FAILs, attempts < limit | FIX |
| VERIFY | a gate is UNVERIFIED, or attempts exhausted | BLOCKED |
| REVIEW | APPROVED | RECORD |
| REVIEW | CHANGES_REQUIRED, attempts < limit | FIX |
| REVIEW | BLOCKED verdict, or attempts exhausted | BLOCKED |
| FIX | developer session done | VERIFY |
| RECORD | PROGRESS/wiki entries written in the worktree | COMMIT |
| COMMIT | diff gate passes, commit made | NEXT_ITERATION |
| COMMIT | diff gate fails | BLOCKED |
| NEXT_ITERATION | always | SELECT_TASK |
| any non-terminal | stop requested, or usage limit | PAUSED |
| PAUSED | resume (after reconcile) | the stored `resume_state` |
| BLOCKED | resume after a human fix (after reconcile) | ORIENT |

The transitions above are the whole table. `assert_transition(from, to)` raises `InvalidTransition` for anything else; the attempt is logged and the run goes to FAILED.

Terminal states are COMPLETED and FAILED. BLOCKED, PAUSED and AWAITING_APPROVAL are halted states that wait for a human or a resume.

Task statuses are separate from run states: PENDING, IN_PROGRESS, AWAITING_APPROVAL, DONE, BLOCKED, SKIPPED, FAILED.

Every handler is idempotent and checkpoints before it returns. A re-entry after a crash repeats at most the current step. COMMIT is idempotent: it looks for a commit on the work branch that carries the trailer `Devagent-Task: <id>`.

Stop conditions are taken from brief §10: a gate failure whose cause is not understood, a tier that needs a human, a requirement so unclear that any path is a guess, or spent quota. Each one leads to BLOCKED or AWAITING_APPROVAL with a stated reason and a proposed next step. None of them leads to DONE.

---

## 6. SQLite schema (version 1)

All ids are TEXT UUIDs and all times are ISO-8601 UTC TEXT. No column holds a secret, an environment value or document text. Session transcripts live as files under `.devagent/artifacts/`, referenced by path and sha256.

```sql
CREATE TABLE agent_runs (
  id TEXT PRIMARY KEY, state TEXT NOT NULL, resume_state TEXT,
  base_branch TEXT NOT NULL, runtime TEXT NOT NULL CHECK (runtime IN ('mock','claude')),
  config_json TEXT NOT NULL,            -- limits in force for this run
  pid INTEGER, heartbeat_at TEXT, stop_requested INTEGER NOT NULL DEFAULT 0,
  halt_reason TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);

CREATE TABLE tasks (
  id TEXT PRIMARY KEY, source TEXT NOT NULL,      -- manual|brief|progress|shortcut|todo|git
  source_ref TEXT, title TEXT NOT NULL, body TEXT NOT NULL,
  status TEXT NOT NULL, tier TEXT CHECK (tier IN ('DO_FREELY','ASK_FIRST','NEVER')),
  priority INTEGER NOT NULL DEFAULT 100, dedupe_key TEXT UNIQUE,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);

CREATE TABLE iterations (
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES agent_runs(id),
  seq INTEGER NOT NULL, task_id TEXT REFERENCES tasks(id),
  started_at TEXT NOT NULL, ended_at TEXT, outcome TEXT, UNIQUE (run_id, seq));

CREATE TABLE task_attempts (
  id TEXT PRIMARY KEY, iteration_id TEXT NOT NULL REFERENCES iterations(id),
  task_id TEXT NOT NULL REFERENCES tasks(id), n INTEGER NOT NULL,   -- 1 = first try, then fixes
  phase TEXT NOT NULL,                    -- PLAN|RED|GREEN|FIX|REVIEW
  branch TEXT, worktree_path TEXT, base_sha TEXT, head_sha TEXT,
  status TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT);

CREATE TABLE agent_sessions (
  id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES task_attempts(id),
  role TEXT NOT NULL CHECK (role IN ('planner','developer','qa','reviewer')),
  runtime TEXT NOT NULL, external_session_id TEXT,   -- Claude session uuid
  status TEXT NOT NULL,          -- OK|ERROR|TIMEOUT|USAGE_LIMIT|INVALID_OUTPUT|AUTH_BLOCKED
  retries INTEGER NOT NULL DEFAULT 0, exit_code INTEGER,
  input_tokens INTEGER, output_tokens INTEGER, reported_cost_usd REAL, -- as reported, not billed
  transcript_path TEXT, transcript_sha256 TEXT,
  started_at TEXT NOT NULL, ended_at TEXT);

CREATE TABLE approvals (
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
  action TEXT NOT NULL, reason TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('PENDING','APPROVED','REJECTED')),
  decided_by TEXT, decided_at TEXT, note TEXT, created_at TEXT NOT NULL);

CREATE TABLE verification_runs (
  id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES task_attempts(id),
  gate TEXT NOT NULL, command TEXT NOT NULL, expect TEXT NOT NULL CHECK (expect IN ('PASS','FAIL')),
  result TEXT NOT NULL CHECK (result IN ('PASS','FAIL','SKIPPED','UNVERIFIED')),
  reason TEXT, exit_code INTEGER, duration_ms INTEGER, log_path TEXT,
  started_at TEXT NOT NULL);

CREATE TABLE review_findings (
  id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES task_attempts(id),
  verdict TEXT NOT NULL CHECK (verdict IN ('APPROVED','CHANGES_REQUIRED','BLOCKED')),
  severity TEXT CHECK (severity IN ('CRITICAL','HIGH','MEDIUM','LOW')),
  file TEXT, line INTEGER, summary TEXT, resolved_in_attempt TEXT, created_at TEXT NOT NULL);

CREATE TABLE artifacts (
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES agent_runs(id),
  attempt_id TEXT REFERENCES task_attempts(id),
  kind TEXT NOT NULL,              -- plan|diff|transcript|gate_log|review|report
  path TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL);

CREATE TABLE audit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, task_id TEXT,
  actor TEXT NOT NULL,             -- orchestrator|planner|developer|qa|reviewer|human|hook
  kind TEXT NOT NULL,              -- transition|policy_deny|policy_allow|session|gate|commit|approval|recovery
  detail_json TEXT NOT NULL, at TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);   -- hash chain, see below
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_events BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_events BEGIN SELECT RAISE(ABORT,'append-only'); END;
```

**Audit integrity.** The audit log is append-only **at the application layer**: the store has no update or delete path, and the triggers above reject both. SQLite files are not physically immutable. Anyone with file access can drop the triggers and edit rows. Tampering is therefore made detectable rather than impossible:
- Each row stores `hash = sha256(prev_hash, run_id, task_id, actor, kind, detail_json, at)`. The first row chains from 64 zeros.
- `devagent status` and the ORIENT step re-verify the whole chain. A broken chain sends the run to BLOCKED.
- A chain alone cannot reveal rows cut from its end, so every agent commit carries a `Devagent-Audit-Head: <hash>` trailer. That anchors the chain in git: a hash named in a commit must still exist in the chain.

Before any write, `detail_json`, `reason` and `summary` pass through a redactor. It masks values that look like keys or tokens and anything read from `env/`. Gate logs are stored as files. Only a 2 KB tail goes to the Developer prompt.

---

## 7. Permission matrix

The tiers come from brief §4. The orchestrator classifies every planned action. The hook and the diff gate re-check the same rules at runtime and before commit.

| Action | Tier | Orchestrator | Planner | Developer | QA | Reviewer |
|---|---|---|---|---|---|---|
| Read repo files (except `env/.env*`) | DO_FREELY | yes | yes | yes | yes | yes |
| Read `env/.env*` | NEVER | no | no | no | no | no |
| Edit or write files inside its worktree | DO_FREELY | RECORD files only | no | yes, except protected paths | no | no |
| Edit or write outside its worktree | NEVER | `.devagent/` only | no | no | no | no |
| Edit protected paths: `.claude/**`, `.devagent/**`, `devagent/**` | ASK_FIRST (the agent's own rules and state) | no | no | only with an approval that names the path | no | no |
| Edit infrastructure (`docker/**`, `docker-compose*.yml`, `.github/workflows/**`) where the change affects deployment, secrets, networking, data persistence or a security boundary | ASK_FIRST | no | no | only with an approval that names the path | no | no |
| Edit infrastructure where the change affects none of those (for example a comment or a healthcheck interval) | DO_FREELY | no | no | yes | no | no |
| Edit security-boundary product code (`api/app/core/security.py`, `api/app/modules/auth/**`, `src/proxy.ts`) | ASK_FIRST (security-model change, brief §4) | no | no | only with an approval that names the path | no | no |
| Edit dependency manifests (`package.json`, `pnpm-lock.yaml`, `api/pyproject.toml`, `api/uv.lock`, `devagent/pyproject.toml`) | ASK_FIRST (dependency change) | no | no | only with an approval that names the path | no | no |
| Run allowlisted test/lint commands (`uv run pytest/ruff/mypy`, `pnpm test/lint/typecheck`, `git diff/status/log/show`) | DO_FREELY | yes | read-only git | yes | yes | read-only git |
| Run gate commands (build, Compose, smoke, e2e, gitleaks, actionlint, detector) | DO_FREELY | yes (`verify.py`) | no | no | yes, through the orchestrator | no |
| `git commit` on its work branch | DO_FREELY | yes (`workspace.py`) | no | no | no | no |
| `git merge`, `branch -d/-D`, `reset --hard`, `push`, `worktree remove` of non-agent worktrees | ASK_FIRST / NEVER | no | no | no | no | no |
| Delete files | ASK_FIRST, unless created by the same task | diff gate checks | no | allowed only for files the task created | no | no |
| Install dependencies (`pnpm add`, `uv add`, global installs) | ASK_FIRST | no | no | no | no | no |
| `pnpm install --frozen-lockfile`, `uv sync --frozen` in the worktree | DO_FREELY | yes (setup) | no | no | no | no |
| Network: WebFetch/WebSearch | NEVER (prompt-injection surface) | no | no | no | no | no |
| Real-model eval (Groq) or anything that spends quota | ASK_FIRST | no | no | no | no | no |
| Change PRD scope or requirements, tick a DoD box without evidence | ASK_FIRST / NEVER | no | no | no | no | no |
| Deploy, provision, DNS, paid services, payment | NEVER | no | no | no | no | no |

How each layer applies these rules:
- **Planner and Reviewer.** Sessions run with `--tools Read,Grep,Glob` and `--permission-mode plan`. They have no Bash. The orchestrator gives them the diff as a file.
- **Developer.** Sessions run with `--tools Read,Grep,Glob,Edit,Write,Bash` and `--permission-mode dontAsk --permission-prompts none`. `--allowedTools` lists the command prefixes above. `--disallowedTools` lists `Bash(git push:*)`, `Bash(git commit:*)`, `Bash(git merge:*)`, `Bash(git reset:*)`, `Bash(git checkout:*)`, `Bash(rm:*)`, `Bash(curl:*)`, `Read(env/.env*)`, `WebFetch` and `WebSearch`. The PreToolUse hook re-checks paths (inside the worktree, not protected) and commands (prefix allowlist, no `;`, `&&`, `|`, `$(`, backticks or redirects to paths outside the worktree).
- **The agent cannot change its own permissions.** The settings file and the hook live in `.devagent/` in the main checkout, outside every worktree, and are written by the orchestrator. `.claude/**`, `.devagent/**` and `devagent/**` are protected, so the hook and the commit-time diff gate both refuse such changes without an approval that names the path, even when a single layer misses one.
- **How "affects deployment, secrets, networking, data persistence or a security boundary" is decided.** The check is mechanical and conservative, at plan time and again on the diff:
  - Any change to `.github/workflows/deploy.yml` or `docker/db/**` needs approval.
  - Any added or removed line in `docker/**` or `docker-compose*.yml` that mentions any of these needs approval: `ports`, `expose`, `networks`, `network_mode`, `extra_hosts`, `volumes`, `env_file`, `environment`, `secrets`, `privileged`, `cap_add`, `user`, `ENV`, `ARG`, `EXPOSE`, `VOLUME`, `USER`.
  - Any added or removed line in `.github/workflows/**` that mentions `secrets.`, `permissions` or `deploy` needs approval.
  - Every other infrastructure line is DO_FREELY.

---

## 8. Subagent specifications

All roles are separate headless sessions started by the orchestrator. In-session subagents (`--agents`) are not used in v1, which keeps one role in one process with one tool set. Each role returns JSON validated against a schema (`--json-schema`), which the orchestrator re-validates. Invalid output gets 1 retry; after that the task goes to BLOCKED.

| Role | Input | Tools | Output schema (key fields) | Must not |
|---|---|---|---|---|
| **Planner** | task, `.claude/CLAUDE.md`, relevant brief sections, a file list from grep | Read, Grep, Glob | `{summary, files_to_change[], tests_to_add[{path,name,asserts}], change_class: api\|web\|docs\|mixed, actions_needing_approval[], no_test_reason?, risks[], blocked_reason?}` | change files, run commands |
| **Developer** | plan, phase (RED/GREEN/FIX), worktree path, gate failure tails or review findings | Read, Grep, Glob, Edit, Write, Bash (allowlisted) | `{phase, files_changed[], tests_touched[], notes, blocked_reason?}` | commit, edit protected paths, weaken or skip a test, leave its worktree |
| **QA Engineer** | plan, diff, gate results | v1: deterministic code in `verify.py`. An LLM QA role (checking that tests are adequate) is optional from A2, read-only | `{gates[{gate,result,reason}], test_adequacy: ok\|weak, notes}` | change files |
| **Independent Reviewer** | task, diff, gate results. Never the plan, so it judges the change rather than the intent (as the current `reviewer` agent does) | Read, Grep, Glob | `{verdict: APPROVED\|CHANGES_REQUIRED\|BLOCKED, findings[{severity,file,line,summary}]}` | change files |

Review gate: any CRITICAL or HIGH finding forces CHANGES_REQUIRED, even if the verdict says APPROVED. MEDIUM findings go to FIX while attempts remain. LOW findings are recorded as deferred minors in the RECORD step.

---

## 9. Runtime integration strategy

**A0, mock.** `MockRuntime` reads a script, either per task or as a default: for each role and phase, it returns a result, and can optionally apply file edits, sleep, raise or return a usage-limit status. The mock is what proves the loop, persistence, stop, restart and resume without spending any Claude usage.

**A2, Claude Code.** `ClaudeCodeRuntime.run()` does the following:
1. **Preflight.** It runs `claude auth status` (AD-04).
2. **Launch.** It runs:
   ```
   claude -p --output-format stream-json --verbose \
     --setting-sources project --settings .devagent/claude-settings.json --strict-mcp-config \
     --tools … --allowedTools … --disallowedTools … --permission-mode … --permission-prompts none \
     --json-schema <role schema> --session-id <uuid> \
     --append-system-prompt-file <role prompt>
   ```
   The working directory is the worktree, and the child gets the filtered environment.
3. **Streaming.** It streams events to `.devagent/artifacts/.../transcript.jsonl` and enforces the wall-clock timeout by killing the process group.
4. **Parsing.** It reads the final `result` event: subtype, `is_error`, `session_id`, `usage` and the structured output.
5. **Classification.** It maps the outcome to a status:
   - OK
   - ERROR: 1 retry on an infrastructure-looking error
   - TIMEOUT: no retry
   - USAGE_LIMIT: the run goes to PAUSED, and the reset time is stored if one is reported. No retry and no wait loop.
   - INVALID_OUTPUT
   - AUTH_BLOCKED
6. **FIX phase.** FIX first tries `--resume <developer session id>` to keep context. If that fails, it starts a fresh session with the failure summary.

Subscription constraints, stated rather than assumed:
- Usage is limited and shared with the author's interactive use.
- The agent records usage reported per session (tokens; cost is "as reported", not billed) and stops at the sessions-per-run cap.
- How the CLI reports a subscription usage limit in stream-json is **unverified**. A2 must capture a real sample, or document the gap, before it relies on one.

A2 verification checklist, all on one real, trivial task:
- `authMethod` stays `claude.ai`.
- The `init` event lists only the intended tools, no MCP servers, and no user plugins or hooks.
- A denied command appears as a deny in both the transcript and `audit_events`.
- No `ANTHROPIC_*` variable reaches the child.

If any check fails, A2 stops and reports it.

---

## 10. A0 implementation breakdown

See `A0_PLAN.md`.

---

## 11. Risks and unresolved questions

### Risks

| # | Risk | Mitigation |
|---|---|---|
| R1 | Subscription login expires on **2027-01-01**, 9 days from now. On expiry Claude Code may offer a Console sign-in, which bills API usage. | The AD-04 preflight blocks on a wrong auth method or near expiry. The author must run `/login` before A2. |
| R2 | User-level plugins and hooks leak into headless sessions and change behaviour. | `--setting-sources project` and `--strict-mcp-config`, verified from the `init` event in A2. |
| R3 | Shared Docker stack: the gates rebuild the `helix` containers from worktree code, so the running stack holds unmerged code. | Sequential only. The run summary names the image source. Stack gates run only for change classes `api`/`web`. `devagent stop` leaves the stack as it is and says so. |
| R4 | Worktree setup cost (`pnpm install`, `uv sync`) on every task. | Both use local caches (pnpm store, uv cache) with frozen lockfiles. Nothing is installed globally. The cost is measured in A0's real-git test. |
| R5 | The Developer games the TDD gate, for example with a test that fails for an unrelated reason. | The RED log is shown to the Reviewer, which must confirm the failure matches the intended behaviour. |
| R6 | Prompt injection through repo content (seeded demo documents, eval data). | No network tools, the command allowlist, the protected paths and the diff gate. Documents under `api/app/cli/demo_*` are data, never instructions. |
| R7 | The audit log grows without limit. | It is local and git-ignored. `devagent prune --before <date>` is planned for A3. |

### Decisions (the author, 2026-12-23)

| # | Question | Decision |
|---|---|---|
| Q1 | Commit the brief and `docs/agent/` on a new branch `agent-a0` cut from `m9-deploy-readiness`? | **Yes.** The first commit on `agent-a0` holds these documents only. |
| Q2 | Base branch for agent work branches? | **`m9-deploy-readiness`.** No automatic merge or push. |
| Q3 | Worktrees outside the repo at `../Customer_support.worktrees/`? | **Yes.** |
| Q4 | Protected paths? | **Modified.** Protected (approval required): `.claude/**`, `.devagent/**`, `devagent/**`. `docker/**` and `docker-compose.yml` are not permanently prohibited. Infrastructure changes need approval only when they affect deployment, secrets, networking, data persistence or security boundaries (§7). |
| Q5 | When a task needs approval? | **Pause the whole run in AWAITING_APPROVAL.** Never skip the task or pick another one. |
| Q6 | The real A2 task? | **Deferred.** It is chosen after A0 and A1 are implemented and verified. |

Further conditions from the author: A0 uses only the mock runtime (no Claude, Groq, network or quota); the audit log is append-only at the application layer with hash-chain checks (§6); every acceptance test is verified by real execution, including failure-injection and crash-recovery tests.

---

## 12. A0 acceptance tests

See `A0_PLAN.md` §3.

---

## 13. Deviations from this design found during A0 (accepted by the author, 2026-12-23)

Each deviation is implemented and covered by a test. None widens what the agent may do; D4 and D10 make the policy stricter. The author accepted D1–D11 as written on 2026-12-23; they are now part of this design.

| # | Deviation | Why | Where |
|---|---|---|---|
| D1 | New transition FIX → BLOCKED. | A FIX session can fail (usage limit, invalid output twice) or produce a diff the policy refuses; the run must halt there, not pretend to verify. | `devagent/src/devagent/states.py` |
| D2 | Any non-terminal state may go to FAILED. | An internal error (exception in a handler) ends the run with an audit row instead of a crash with no record. | `states.py`, `orchestrator.py` |
| D3 | Schema additions: `agent_runs.current_task_id`, `agent_runs.current_iteration_id`; `iterations.branch`, `worktree_path`, `base_sha`; `approvals.scope_json`; audit `prev_hash`, `hash`. | Recovery needs to know which task, branch and worktree a crashed run held, and an approval must name the exact files it covers. The hash columns implement §6's chain. | `store.py` |
| D4 | Compose files: only lines matching a harmless-key allowlist (comments, `interval`, `timeout`, `retries`, `start_period`, `start_interval`, `restart`, `healthcheck`, `test`, `condition`, `depends_on`, `container_name`) pass without approval. Any other changed line is ASK_FIRST. | The §7 denylist missed a bare port mapping (`- "5433:5432"`). An allowlist fails closed. | `policy.py` `diff_gate` |
| D5 | `.dockerignore` excludes `devagent` and `.devagent`. | `docker/web.Dockerfile` runs `COPY . .`; orchestrator code and its SQLite state must never enter a product image. | `.dockerignore` |
| D6 | The verification runner records each gate's raw outcome (PASS/FAIL) plus the expected outcome in a separate `expect` column; `met()` compares them. The plan test is renamed `test_expect_fail_records_raw_outcome`. | Recording "PASS" for an expected failure would hide what the command did. | `verify.py`, `tests/test_verify.py` |
| D7 | `diff_gate` has no `created_by_task` parameter. | The diff is taken against the task's base commit, so every deletion it sees is of a file that existed before the task. | `policy.py` |
| D8 | CLI: exit 0 for COMPLETED, PAUSED or AWAITING_APPROVAL, 3 for BLOCKED, 1 for FAILED, 2 for a refused command. `reconcile` is a dry run (only `resume` acts). `start` refuses while the latest run is not terminal. `start --runtime claude` is refused in A0. | Scripts need distinct outcomes; a second `start` must not orphan a halted run. | `cli.py` |
| D9 | Reconcile: a lost worktree with no task commit is recreated from its branch, the uncommitted work is recorded as LOST, and the run redoes IMPLEMENT. A dirty worktree goes to VERIFY only if a GREEN or FIX attempt exists; otherwise IMPLEMENT continues at GREEN. | Found by AT-2: a stop between RED and GREEN otherwise blocked with "nothing to verify". | `recovery.py`, `tests/test_recovery.py` |
| D10 | The PreToolUse hook also treats security-boundary files (`api/app/core/security.py`, `api/app/modules/auth/**`, `src/proxy.ts`) and dependency manifests as needing approval, not only the commit-time diff gate. | Deny the write when it is attempted, not only at commit. | `policy.py` `check_path` |
| D11 | RECORD writes only the `report.md` artifact in A0. It does not edit `docs/PROGRESS.md` or the wiki. | Product documents change only through a reviewed task; writing them is A1 work. | `orchestrator.py` |


---

## 14. Independent review of A0 (2026-12-23) and what changed

A fresh reviewer read `8646956..f6a270b` and probed it in temp repos. Each finding below has a regression test in `devagent/tests/test_review_a0.py` (written first and seen failing, except M1, written with its fix).

| # | Finding | Status |
|---|---|---|
| C1 | The Developer could overwrite the worktree's `.git` gitfile (`.GIT` on a case-insensitive disk), so `git add`/`commit` ran against the main checkout and committed to its branch. | Fixed: `Workspaces.assert_own` checks the git dir and branch before every add, diff and commit; any `.git` path component, in any case, is git metadata. |
| C2 | `check_command` checked text before shell expansion: `~`, `$HOME`, globs and `git diff --no-index` could read `env/.env` or `~/.ssh`. | Fixed: `$ ~ * ? [ ] { } \` are refused and `--no-index` is denied. |
| C3 | Allowlisted test runners and every gate execute code the Developer wrote, with the author's full user privileges (read `env/.env`, write `.claude/`, use the SSH agent, commit). The worktree is a directory, not a sandbox; AD-09's "isolated worktree" layer does not isolate. | **Decided 2026-12-23: container isolation (§15); implemented and tested in `b7f10ee`.** |
| I1 | Path rules were case-sensitive on a case-insensitive disk (`.CLAUDE/`, `env/.ENV`, `Package.json`). | Fixed: matching is case-insensitive. |
| I2 | The hook exited 1 (not a block) when it could not open its database. | Fixed: any hook error exits 2. |
| I3 | A commit made by gate code with a forged `Devagent-Task` trailer was accepted as the task's commit. | Fixed: COMMIT refuses any commit ahead of base unless it is one clean task commit (the crash-after-commit case). |
| I4 | A crash between task selection and the PLAN transition orphaned the task. | Fixed in A1 (AT-17). |
| I5 | A crash after the RED session, before the RED gates, skipped the TDD check. | Fixed: the RED attempt is DONE only after its gates fail as required. |
| I6 | `Halt(BLOCKED)` from CREATE_WORKSPACE or RECORD raised `InvalidTransition` out of the loop. | Fixed: a halt to a state the table does not allow becomes FAILED (allowed from every live state, D2), with the reason recorded. The transition table is unchanged. |
| I7 | Time spent waiting for an approval or in PAUSED counted against the task timeout. | Fixed: the timeout clock restarts when the run leaves PAUSED, AWAITING_APPROVAL or BLOCKED. Each restart needs a human action, so the loop stays bounded. |
| I8 | Redaction ate closing quotes and corrupted JSON before it was parsed back. | Fixed: redacted values stop at quotes, commas and semicolons. |
| I9 | Audit anchors (`Devagent-Audit-Head`) were never checked, so a truncated audit tail went unnoticed. | Fixed: ORIENT checks every agent commit's anchor. Consequence: deleting `.devagent/state.db` while agent branches exist blocks ORIENT, by design. |
| I10 | Gate scripts (`scripts/*.sh`, test configs) are writable by the Developer, so it controls those verdicts. | **Contained by §15:** such a script now runs only in the sandbox, so it cannot reach the host. It can still bend its own verdict (for example by weakening a test), so verdict integrity rests on the Reviewer reading the diff. |
| M1 | Redaction missed JSON keys, URL credentials and Basic auth. | Fixed. |
| M2–M9 | Raw gate logs on disk until the gate ends; FIX feedback lost after a crash; reconcile BLOCKED without blocking the task; plan test paths not validated; `git worktree prune` scope; binary files and `.dockerignore` unchecked by the diff gate; duplicate gate rows after a VERIFY crash; approvals not tied to a plan version. | Triage 2026-12-24 (PROGRESS): M4 already resolved in the code. **Fixed** in commit `78075b9`: M5 (RED blocks when a planned test is missing, absolute, outside the diff or a symlink) and M8 (`gates_for` keeps the latest row per gate). M3 deferred as unreachable (after GREEN the tree is dirty, so reconcile goes to VERIFY). M2, M6 and M9 stay deferred. M7 needs the author's ruling (diff-gate policy). |

### Deviations introduced by these fixes and by A1 (listed for the author's review)

| # | Change | Effect |
|---|---|---|
| D12 | `check_command` refuses `$ ~ * ? [ ] { } \` and `--no-index`; path rules are case-insensitive; any `.git` component is git metadata. | Stricter than §7. Some legitimate commands (a pytest node id with `[param]`) are now refused. |
| D13 | Config key `discovery_ref` (default: the base branch); the repo config sets `HEAD`, because `docs/AGENT_LOOP_BRIEF.md` exists only on the devagent branch. | Discovery reads documents from the devagent branch; product code is the same on both. |
| D14 | A halt to a state the transition table does not allow from the current state becomes FAILED. | No new transition; the run ends instead of crashing. |

### C3: the decision A2 needs

Before A2 lets a real Developer session write code that the gates then run, one of these is needed:
1. **Container gates (recommended).** Run Developer Bash commands and the unit/lint/type/build gates in a throwaway Docker container: only the worktree mounted, no network, no host home, no SSH agent, no repo `.git` outside the worktree. The stack gates (`docker compose`) stay on the host, with the existing diff-gate rules for compose and Dockerfiles. Cost: $0, slower gates, a devagent image to maintain.
2. **macOS `sandbox-exec` profile.** Deny reads of `env/`, `~/.ssh` and the keychain, writes outside the worktree, and network. Cost: $0; `sandbox-exec` is deprecated and macOS-only.
3. **Accept the risk in writing** for A2's single trivial verification task, with the Reviewer and the diff gate as the only checks.

### Independent review of A1 (2026-12-23)

A second fresh reviewer read the A1 change plus the fixes above. Regression tests: `devagent/tests/test_review_a1.py`, each seen failing first.

| # | Finding | Status |
|---|---|---|
| 1 | The I3 fix could still be bypassed: gate code that committed everything with a forged trailer left a clean tree, and the forged commit was accepted. | Fixed: before committing, COMMIT records the staged tree (`commit_intent` audit event); a commit found on the branch counts as the task's only if its parent is the base and its tree is the recorded one. |
| 2 | Audit anchors from every `agent/*` branch blocked ORIENT forever for a fresh or second state DB. | Fixed: only anchors of commits for tasks this DB marked DONE are checked. |
| 3 | RECORD followed a symlinked `docs/PROGRESS.md` and wrote outside the worktree. | Fixed: RECORD refuses a target that is, or passes through, a symlink (the run fails, D14). |
| 4 | The I8 redaction change left the tail of secrets containing `, ; ' "`. | Fixed: plain text redacts to the next whitespace again (A0 behaviour); JSON is redacted structurally (`redact_obj`, `redact_json_text`) so it stays parseable. |
| 5 | Discovery checked NEVER wording only in the title, which is cut at 120 characters. | Fixed: the full item text is checked. |
| 6 | After reconcile blocked a run, the task stayed IN_PROGRESS, and the A1 selection fix re-planned it in the same iteration. | Fixed: a reconcile block marks the task BLOCKED and ends the iteration; selection resumes only a task with no attempts. |
| 7 | An env file under a quoted (non-ASCII) path escaped the exclusion. | Fixed: unquoted paths and case-insensitive excludes. |
| 9 | RECORD wrote model text unredacted and multi-line (could inject a `## Definition of Done` heading); skips were silent. | Fixed: redacted, one line per field; a `record_skipped` audit event names missing files. |
| 12 | The `~` rule refused `git diff HEAD~1`. | Fixed: only a tilde the shell would expand is refused. `[`, `*`, `?` stay refused (pytest `[param]` ids and quoted globs cannot be used). |
| 13 | The reviewer prompt spelled severities in lowercase; the schema wants uppercase. | Fixed. |
| 8, 10, 11, 14 | Each resume restarts the task clock (bounded by the session limits); dedupe keys use mutable text and stale tasks are never retired; `discovery_ref = "HEAD"` follows the main checkout's branch and an unknown ref queues nothing silently; the `mid_tx` seam covers transition writes only. | 11 **fixed** in commit `78075b9`: an unknown discovery ref is refused and audited. 8, 10 and 14 stay deferred. |


---

## 15. Decision: container isolation for agent-triggered execution (C3, I10)

**Decided by the author on 2026-12-23: Option 1, container-based isolation.** Agent-triggered execution of repository-controlled code (gates, RED checks, setup, prechecks, the scripts they call) runs only inside a throwaway container. There is no fallback to host execution: when isolation cannot be shown, the gate is UNVERIFIED and the task cannot commit.

### Boundary

| Rule | How |
|---|---|
| Only the task worktree is mounted | one bind mount, worktree → `/work`; refused when the path is the main checkout, inside it, or a home directory. Dependencies come from the image (`node_modules` through a read-only named volume `devagent-nm-<tag>`, the API venv and embedding model in `/opt`). |
| No credentials, `env/.env`, home, SSH socket, main checkout or Docker socket | the container's environment is an explicit allowlist (no host variables are inherited); no other mount; a worktree that holds any `.env`/`.env.*` file is refused. |
| No network by default | `--network none`. A gate that declares `services = ["postgres"]` gets a per-run `--internal` network (no route out) shared only with a throwaway `pgvector` container. |
| Non-root, restricted filesystem | `--user <host uid>:<gid>`, `--read-only` root, `/tmp` as a size-limited tmpfs, `--cap-drop ALL`, `--security-opt no-new-privileges`. |
| Limits and timeouts | `--memory` (= `--memory-swap`), `--cpus`, `--pids-limit`; on timeout the container is removed (`docker rm -f`), not only the client. |
| Image provenance | `devagent sandbox build` builds `devagent-gates:<tag>` from the **base branch's** dependency manifests (`git show`, never the worktree); `<tag>` is a hash of those manifests. A worktree whose manifests hash differently is UNVERIFIED ("rebuild the sandbox image"). Building the image uses the network; running gates never does. |

### What still runs on the host

- The orchestrator itself, its git operations, and `git diff --check` (a gate marked `host = true`; the loader allows only `git diff` there).
- Nothing else. The Compose stack, smoke and Playwright gates need the host Docker socket, which a sandbox must not have, so devagent records them as SKIPPED ("needs the host Docker socket") and never runs them. A human runs them before merging.
- `web-build` and `bundle-secrets` are SKIPPED too: `next/font/google` downloads the fonts during `next build`, which fails with no network (first sandbox probe, 2026-12-23: "Failed to fetch Overpass from Google Fonts"). `bundle-secrets` scans that build's output. Opening the network for one gate would let repository code reach the internet, so devagent does not do it. Moving the app to `next/font/local` would let both gates run; that is a product change for the author to decide.

### Separation from Claude Code permissions

Claude Code sessions keep their own layers (tool allowlist, hook, `--permission-mode`). The Developer's Bash allowlist no longer includes test runners (`uv run pytest/ruff/mypy`, `pnpm test/lint/typecheck`, `pnpm exec …`): they would run repository code on the host. The Developer gets test feedback only from the orchestrator's sandboxed RED/VERIFY gates (deviation D15). Sandbox settings live in `devagent/config.toml` `[sandbox]` (a protected path) and are never visible to or changeable by a session.

### Implementation (branch `agent-a2`, commits `b7f10ee`, `48b1d84`)

- `devagent/src/devagent/sandbox.py`:
  - `mount_refusal` refuses the main checkout or any directory holding it, a home directory or one holding it, anything not strictly under `worktree_root`, symlinks, and paths with a comma (the `--mount` separator).
  - `env_file_in` refuses a worktree holding an env file or directory at any depth, in any case.
  - `docker_run_argv` builds the flags above, plus `--rm --init --pull never` and a label for cleanup. Every `--env` is `NAME=value`, so no host value is copied.
  - `DockerSandbox.preflight` checks the mount, env files, the image tag and the `node_modules` volume. `run` repeats the preflight, then starts the gate container. With `services = ["postgres"]` it first starts the database: read-only, uid 999, `--cap-drop ALL`, 1 GiB, 256 PIDs, its `init.sql` taken from the base branch, never from the worktree. Teardown happens in `finally`.
  - `build_image` and `build` support `devagent sandbox build`.
- `verify.run_gates(..., executor=)`:
  - `unsupported` gates are SKIPPED with their reason;
  - `host` gates run `git diff --no-ext-diff --no-textconv …` on the host;
  - every other gate, its precheck included, goes to the executor. A preflight refusal makes the gate UNVERIFIED without running anything, and so do docker exit codes 125, 126 and 127.
- `config.load_config` refuses:
  - gates that run repository code when no `[sandbox]` section exists;
  - a host gate that is not a plain `git diff`;
  - unknown services;
  - credential-like sandbox env names;
  - invalid limits.
- The orchestrator builds a `DockerSandbox` from the config. The only other executor, `HostExecutor`, lives in `devagent/tests/harness.py` for the in-process state-machine tests and is not importable from `src/`.
- `devagent/config.toml`:
  - no setup gates, because dependencies come from the image;
  - the Postgres prechecks are gone, because the database is a service now;
  - `pnpm_config_verify_deps_before_run = "false"`, because pnpm 11 otherwise tries to reinstall into the read-only volume;
  - tmpfs mounts over `node_modules/.vite-temp`, `.vite` and `.cache`, where Vite writes.
- D15 is implemented in `policy._ALLOWED`.

### Evidence (2026-12-23)

- devagent suite: 395 passed, ruff and mypy clean.
- `tests/test_sandbox_docker.py` (17 tests) probes a real container from inside. The probes check:
  - no route and no egress;
  - uid and gid equal to the host user;
  - no host variable or canary credential;
  - exactly one host mount, at `/work`;
  - no Docker or SSH socket, home directory or main checkout;
  - a read-only root;
  - CapEff, CapPrm and CapBnd all 0, and NoNewPrivs set;
  - memory, swap, PID and CPU limits;
  - removal on timeout;
  - an env file, a stale manifest and a missing command each giving UNVERIFIED;
  - Postgres reachable on the internal network while egress is not.
- Mutation check: removing each boundary flag (`--network`, `--user`, `--read-only`, `--cap-drop`, `--pids-limit`, an inherited `--env`, an extra bind mount) made its test fail. The first read-only probe did not detect the mutation, because a non-root user cannot write `/etc` anyway, so it now asserts the root mount's `ro` flag.
- Real HELIX gates through devagent: run `c421f794`, task `1176038e`, mock runtime, image `devagent-gates:77baf8dd2e9f7c57`, agent commit `f6ec6f2`.
  - Passed (11): RED `api-new-tests` failed (exit 2) and then passed; `whitespace` (host); `api-pytest` against the service database (87 s); `api-ruff`, `api-format`, `api-mypy`; `web-vitest`, `web-lint`, `web-typecheck`.
  - SKIPPED with their reasons (5): `web-build`, `bundle-secrets`, `stack-up`, `smoke`, `e2e`.
  - No gate container or network was left behind.
- The first task of that run (`baf72932`) is BLOCKED and stays recorded. Its web gates failed on the `npm_config_` spelling that pnpm 11 ignores; `48b1d84` fixed that.

### Independent review of the sandbox (2026-12-24, fresh reviewer, diff `012d654..48b1d84`)

| # | Severity | Finding | Status |
|---|---|---|---|
| S1 | CRITICAL | Code in the container could get code run on the host. It rewrote the worktree's `.git` gitfile, or planted a nested `.git`, with `core.fsmonitor`; the next host git command (`inspect`'s `git status`, the host gate, the Developer's git) ran it as the author. Reproduced here before the fix: `Workspaces.inspect` created a host-only marker file. | **Fixed.** The gitfile is bind-mounted read-only over itself. Nested `.git` entries are refused by the preflight, and a gate that leaves one ends UNVERIFIED. Every host git call in a worktree goes through `Workspaces.host_git`. First, `guard()` checks files only: no planted metadata, a gitfile that matches the admin dir registered in the main repo, and HEAD on the task branch. Then git runs with `--git-dir` and `--work-tree` pinned, and with fsmonitor, hooks and submodule recursion switched off (`workspace.SAFE_GIT`). A host gate without that pinned argv is UNVERIFIED. Developer sessions start only after `guard()`. Tests: `tests/test_review_sbx.py::test_s1_*`. |
| S2 | MEDIUM | The pgvector image declares `VOLUME /var/lib/postgresql/data`, so every service run left an on-disk anonymous volume holding that run's data. | **Fixed.** The tmpfs is on that exact path, and removal uses `rm -fv`. Test `test_s2_postgres_service_leaves_no_volume`. The anonymous volumes already on the machine were not deleted: they cannot be told apart from volumes devagent did not create. |
| S3 | MEDIUM | A crash left the gate container (with read-write access to the worktree), the postgres container and the network running. | **Fixed.** Every container and network carries `devagent.repo=<hash of the repo path>`. ORIENT calls `reap()`, which removes only this repo's leftovers and audits `sandbox_reaped`. Tests `test_s3_*`. |
| S4 | LOW | `sandbox build --ref <agent branch>` would run manifest-controlled build code as root, with network. | **Fixed.** `--ref` was removed; the build reads only the base branch. Deferred: base images are pinned by tag, not digest. |
| S5 | LOW | `*.env` and `.envrc` were not detected, and a comma in a config path reached `--mount`; docker rejected it only by accident. | **Fixed.** Tests `test_s5_*`. |

The reviewer confirmed these hold (with probes):
- no symlink escape;
- no egress from the internal network;
- the `node_modules` volume is read-only, so one task cannot poison it;
- only the worktree is mounted, with no socket and no home directory;
- uid 501, `CapEff` 0, `no-new-privileges`, a read-only root;
- `--pull never` on every run;
- `child_env` for the docker CLI.

### Second independent review (2026-12-24, fresh reviewer, re-verifying S1–S5)

S2–S5 held. S1 did not fully hold. Each fix below was seen failing first (`devagent/tests/test_review_sbx.py::test_r*`) and is in commit `b8aafc4`.

| # | Severity | Finding | Status |
|---|---|---|---|
| R1 | HIGH | The macOS host disk is case-insensitive. The read-only mount covered `/work/.git` but not `/work/.GIT`, so a gate rewrote the gitfile through the alias and reported PASS. `guard()` then blocked devagent, but a human running plain git in the worktree would have run a planted fsmonitor. Reproduced here: the gitfile became `gitdir: .x`. | **Fixed.** Every existing case alias of `.git` is mounted read-only too. `DockerSandbox.run` snapshots the gitfile, restores it if a gate changed it, and reports the gate UNVERIFIED. |
| R2 | MEDIUM | Directories shaped like a bare repository (`HEAD`, `objects/`, `refs/`) were not detected as planted git metadata. | **Fixed** in `git_metadata_in`. |
| R3 | MEDIUM | Host git in a worktree still read global and system config, whose filter drivers (for example git-lfs) a planted `.gitattributes` can trigger. | **Fixed.** Host git in a worktree runs with global and system config switched off. The commit identity is read from the main repository and passed on commits only (commit `b805351`, so gate command rows in the state DB carry no name or email). |
| R4 | LOW | A container that survived `docker rm -fv` after a timeout gave FAIL, not UNVERIFIED. | **Fixed.** |
| R5 | LOW | Refusals did not tell a human not to run git in the worktree. | **Fixed** for `guard()` and post-run refusals. |

### Third verification (2026-12-24, fresh reviewer, diff `b8aafc4`)

R1 and R3 held under real probes. The reviewer could not repoint the gitfile through any case alias, a rename, a hard link, a truncate or a directory swap. Unicode look-alike names became separate files. Nothing CRITICAL or HIGH was found. The residuals were fixed test-first (`test_v*`, commit `6ec8ed3`).

| # | Severity | Finding | Status |
|---|---|---|---|
| V1 | MEDIUM | A git dir with a symlinked HEAD (even a dangling one) was not detected, and plain git in it ran a planted fsmonitor. A `commondir` admin dir was not detected either. | **Fixed** in `git_metadata_in`. |
| V2 | LOW | With a wedged daemon, `rm` and `inspect` both failed, and the timeout still gave FAIL. | **Fixed.** A timed-out gate is UNVERIFIED unless docker confirms the container is gone. |
| V3 | LOW | An inherited `GIT_CONFIG_PARAMETERS` (set when devagent is launched from `git -c`, a hook or an alias) could define a filter that a planted `.gitattributes` runs on the host. | **Fixed.** Host git runs without any `GIT_*` variable (`policy.host_git_env`). |
| V4 | LOW | The preflight's planted-metadata refusal did not carry the warning. | **Fixed.** |
| V5 | LOW | The author's email reached gate command rows. | **Fixed** in `b805351`, before the report arrived. |

Known consequence, accepted: a global `core.excludesFile`, `commit.gpgsign` or `safe.directory` no longer applies to devagent's host git in a worktree. None is set on this machine. Elsewhere, globally ignored files could be staged or commits could be unsigned.

Not checked by any reviewer: case-sensitive volumes, Linux hosts.

Evidence on the final code (`6ec8ed3`): devagent pytest 430 passed; ruff, format and mypy clean. Real HELIX run `cc13136a` (task `bc4336b1`) gave RED api-new-tests FAIL, then PASS. All 11 runnable gates passed (api-pytest 77.6 s with postgres) and 7 were SKIPPED with their reasons. No gate container or network was left behind, the volume count stayed at 58, and no gate row carries an email.
