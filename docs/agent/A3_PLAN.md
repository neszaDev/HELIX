# A3: the continuous, bounded loop. Implementation plan

Status: written 2026-12-24 under the author's continuous-execution authorization, inside the approved design (`ARCHITECTURE.md` R7, AD-11 limits, the loop policy in the authorization). Branch `agent-a2`; A3 continues on the same branch, because A2's Claude runtime is not merged.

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
