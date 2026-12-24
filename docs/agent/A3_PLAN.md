# A3: the continuous, bounded loop. Implementation plan

Status: written 2026-12-24 under the author's continuous-execution authorization, inside the approved design (`ARCHITECTURE.md` R7, AD-11 limits, the loop policy in the authorization). Branch `agent-a2`; A3 continues on the same branch, because A2's Claude runtime is not merged.

**A3 is implemented, reviewed and verified** (commits `6f868a9`, `121a6dc`; evidence in the Verification section below). Status by the CLAUDE.md terms: tested with the mock runtime on HELIX. A loop with the Claude runtime is not run, by design (T3).

**Goal:** `devagent loop` runs one bounded run after another. Between runs it checks that state and git agree, discovers new work, and stops at the first boundary. `devagent prune` keeps the artifact directory bounded.

## Global constraints

- Never unbounded. `--max-runs` is required (1–20), and each run keeps its own limits (`tasks_per_run`, `sessions_per_run`, timeouts, one transient retry).
- The loop stops, with the reason printed and audited, on the first of:
  - a run that ends anything but COMPLETED (PAUSED, as for a usage limit; BLOCKED; FAILED; AWAITING_APPROVAL);
  - no pending task after discovery;
  - a broken audit chain;
  - a dirty main checkout;
  - a reconcile that finds work to repair;
  - `--max-runs` reached;
  - a stop request.
- There is no waiting and no retry between runs. A usage limit pauses: the loop ends and a human resumes later.
- Discovery uses the existing `discover` and `enqueue`. NEVER-tier items stay excluded, and ASK_FIRST items stop at AWAITING_APPROVAL inside the run, as before.
- `prune` deletes only files under `<state_dir>/artifacts` older than `--before`. It never deletes database rows, the audit log, worktrees or branches. It is a dry run unless `--apply` is passed, and each applied prune is audited with counts.

## Tasks

### T1. `devagent loop --runtime R --max-runs N [--script S] [--claude-bin B] [--no-discover]`
- Before each run:
  - the audit chain is ok;
  - `git status --porcelain` of the main checkout is empty;
  - `reconcile` of the latest run reports nothing to do;
  - discovery queues new candidates unless `--no-discover` is passed;
  - at least one task is PENDING.
- Each run is `start` with the same runtime. A refused start (for example, the login preflight) stops the loop with exit 2.
- Exit codes are those of the last run, or 0 when the loop stopped because no work was left.

### T2. `devagent prune --before YYYY-MM-DD [--apply]`
- Lists or deletes the artifact files whose mtime is before the date. Symlinks are never followed; only regular files are removed. Empty directories are removed afterwards.
- Prints the count and the bytes. With `--apply`, it audits `prune {before, files, bytes}`.

### T3. Verification
- Mock runtime: a loop of N runs stops for each reason above (one test per reason). The bound holds even when discovery keeps finding work.
- Prune: dry run deletes nothing; `--apply` deletes only old regular files under artifacts; a symlink to a file outside is not followed; audit rows are unchanged in number apart from the new `prune` event.
- One real loop with the mock runtime on HELIX, `--max-runs 2`.
- Real-model loops are not run: they spend shared usage, and A2 T3 already verified the runtime on a real task.

## Review focus
1. A run that ends PAUSED or BLOCKED must stop the loop: never start the next run.
2. Discovery that keeps queuing work must still stop at `--max-runs`.
3. A user change in the main checkout between runs stops the loop, and is never stashed, reset or committed.
4. `prune` with a date in the future, or `--before` missing, never deletes anything outside artifacts.
5. A crash in the middle of a loop leaves the run resumable with `devagent resume`; the loop itself holds no state.

## Deviations from this plan (rulings)

- **No separate reconcile check before each run.** `reconcile` does nothing for a terminal run (`recovery.py`, "run is finished"). The loop refuses to start while the latest run is not terminal (`_refuse_live_run`), so a run that reconcile could repair never reaches the loop. Cost if wrong: none found; a non-terminal run already stops the loop with exit 2.
- **No loop-level stop request.** `devagent stop` acts on the live run: that run ends PAUSED, and a PAUSED run stops the loop like any run that is not COMPLETED. Cost if wrong: a stop sent between two runs is not seen. The window is the time between runs, with no session running.
- **FAILED has no test of its own.** FAILED, BLOCKED and AWAITING_APPROVAL share one branch (`state != COMPLETED`). The PAUSED and BLOCKED cases are tested.

## Independent review (2026-12-24)

Verdict PASS, nothing CRITICAL or HIGH. The fixes are in `121a6dc`. Each test was seen failing first (`devagent/tests/test_review_a3.py`: 8 of 9 RED before the fix).

| # | Finding | Fix |
|---|---|---|
| M1 | The Reviewer got a diff cut silently at 60 000 characters | A larger diff blocks the task for a human review. Nothing is cut, and nothing is committed. |
| M2 | `prune` took no lock and accepted a date in the future | `prune` holds `run.lock` (exit 2 while held) and refuses a future `--before`. |
| M3 | `prune` deleted registered evidence (plans, diffs, reports) and audited only counts | Files in the `artifacts` table are kept. The audit lists the pruned run ids. |
| M4 | No reconcile check, no loop stop request, missing stop-reason tests | Recorded as rulings above. |
| L5 | Refused stops (live run, broken chain, dirty checkout) were not audited | Each one now writes `loop_stop` before exit 2. |
| L6 | `redact_json_text` stripped leading spaces from diff context lines | Text artifacts use `redact()`. JSON artifacts keep `redact_json_text`. |
| L7 | `prune --apply` created `state.db` when none existed | With no state, `prune` creates nothing and exits 0. |
| L8 | The discovery test accepted exit 0 or 3 with `--max-runs 1` | It now pins exit 0, two COMPLETED runs, and the stop reason. Mutation-checked: a no-op discovery fails it. |

## Verification evidence (2026-12-24)

- `cd devagent && uv run --offline pytest -q -p no:randomly`: 519 passed, 0 skipped, run serially. The run includes `test_sandbox_docker` against real Docker. ruff, `ruff format --check` and mypy (21 files) were clean.
- Real HELIX loops with the mock runtime, `--no-discover`, `tasks_per_run = 1`:
  - `--max-runs 2`: runs `3f1ee2d8` and `53b3da87` COMPLETED; `loop_stop` "max runs reached (2)"; exit 0.
  - `--max-runs 5`: run `819d8851` COMPLETED; `loop_stop` "no pending tasks"; exit 0.
  - Afterwards, all three probe tasks were DONE, no gate container was left, and the main checkout was clean.
- Review focus 5 (2026-12-24, after the merge): `test_a_crash_inside_the_loop_is_resumed_then_the_loop_continues` covers it.
  - A kill -9 after a commit inside `loop` leaves the run at COMMIT.
  - A new loop refuses with exit 2, audits the stop, and starts no run.
  - `devagent resume` completes the run without a second commit.
  - The next loop finishes the remaining task.
  - The test was mutation-checked: a loop that ignores a live run fails it. Suite: 520 passed.
