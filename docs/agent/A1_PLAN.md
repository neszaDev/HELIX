# A1: task intelligence. Implementation plan

Status: written 2026-12-23 under the author's continuous-execution authorization (same day), inside the approved design (`ARCHITECTURE.md`). Implemented and tested on branch `agent-a1`, cut from `agent-a0`; two independent reviews and their fixes are in ARCHITECTURE §14.

**Goal:** the agent finds its own work in the repository, gives the Planner the context it needs, and records each finished task in `docs/PROGRESS.md` and `wiki/log.md` inside the task's own commit. Still mock runtime only.

**Spec:** `docs/agent/ARCHITECTURE.md` §2 (source-of-truth table: open-work inputs), §4 (`tasks.py`), §8 (Planner input), D11 (RECORD writes PROGRESS and the wiki from A1).

**Out of A1:** real Claude sessions (A2); the continuous loop and pruning (A3); ticking Definition of Done boxes (the design allows it only with cited evidence; not needed yet, so not built).

## Global constraints

- Standard library only; no new dependency.
- Discovery reads files from the **base branch tree** (`git show <base>:<path>`, `git grep <base>`), never from the working tree, and never any `env/.env*` path.
- Discovery never changes requirements: it only adds rows to the `tasks` queue. A deploy, provisioning, DNS or payment item is never queued (NEVER tier); it is reported and audited as excluded. An item that spends Groq quota is queued at the lowest priority and will halt the run in AWAITING_APPROVAL (Q5).
- TDD for every task.

## 1. Tasks

### T1. Discovery (`tasks.py`)
- `Candidate(source, source_ref, title, body, priority, dedupe_key)`.
- `discover(workspaces, base) -> (candidates, excluded)` from four sources, all read from `base`:
  1. `docs/PROGRESS.md` Definition of Done: each unchecked `- [ ]` line. Priority 10.
  2. `shortcut:` comments: `git grep -n "shortcut:" <base> -- api/app src`. Priority 30. `source_ref` is `path:line`.
  3. `docs/AGENT_LOOP_BRIEF.md` §9 "Deferred minors recorded" bullets, split on `;` into one candidate per item. Priority 50. The body says the item may be stale and must be verified against the code.
  4. Brief §9 "Next actions" numbered items. Priority 90.
- `dedupe_key = sha256(kind + normalized text)[:24]`; whitespace and case are normalized, line numbers are not part of the key.
- Exclusion: text matching the NEVER patterns of `policy.classify` (deploy, provision, DNS, payment, push…). Lowered priority 95: text mentioning Groq or a real-model eval.
- `enqueue(store, candidates) -> (added, existing)`: inserts only new `dedupe_key`s, one `discover` audit event with counts.
- CLI: `devagent discover [--dry-run] [--json]`.

### T2. Planner context
- The PLAN session receives `claude_md` (`.claude/CLAUDE.md` from base), `source`/`source_ref`, and `candidate_files`: up to 20 tracked files from `git grep -l -i -F` over the base tree for up to 5 distinctive words of the title (plus the `source_ref` file for a shortcut).
- Role prompts live in `devagent/src/devagent/prompts/{planner,developer,reviewer}.md` (used by A2's runtime; checked for presence and key rules in tests).

### T3. RECORD writes PROGRESS and the wiki log in the worktree
- Before COMMIT, RECORD inserts an entry above `## Definition of Done` in `docs/PROGRESS.md` (or appends it if the heading is missing) and appends one `## [date] ingest | agent task …` entry to `wiki/log.md`, when those files exist.
- The entry cites the run and task ids, the branch, every gate with its raw result and expectation, the review verdict, and deferred LOW/MEDIUM findings.
- Idempotent: an entry carrying `devagent task <id8>` is not written twice (resume after a crash in RECORD or COMMIT).

### T4. A0 item: crash inside a SQLite write
- Fault seam `DEVAGENT_FAULT=mid_tx:<STATE>` in `Store.set_state()`, after the transition's writes and before its COMMIT (as built: transition writes only; other transactions are not covered). A killed process leaves no partial row; `PRAGMA integrity_check` is `ok`; the audit chain verifies; resume completes.

## 2. Acceptance tests (`devagent/tests/test_a1.py`)

| ID | Asserts |
|---|---|
| AT-11 | Discovery finds all four source kinds in a fixture repo, from the base branch: a `shortcut:` added only in the working tree is not found. |
| AT-12 | A second `discover` adds nothing; queued titles are unchanged. |
| AT-13 | A deploy item is excluded (not queued, listed, `discover` audit counts it); a Groq eval item is queued at priority 95. |
| AT-14 | A fixture `env/.env` holding a fake secret and a `shortcut:` comment is never read: no candidate cites it and the secret is absent from the DB dump. |
| AT-15 | The PLAN assignment carries `claude_md` and a non-empty `candidate_files` including the shortcut's file. |
| AT-16 | `discover` then `start --runtime mock` commits a task whose commit contains a PROGRESS entry and a wiki log entry; a resume after a kill in COMMIT does not duplicate them. |
| AT-17 | SIGKILL inside the SELECT_TASK → PLAN transition (`mid_tx:PLAN`) leaves an intact DB and a verifiable audit chain, and resume completes. |

Every A0 test keeps passing unchanged.
