"""Run lock and crash recovery (AD-06, ARCHITECTURE §5).

After a crash the stored state may be ahead of or behind git. `reconcile` compares the
current task's SQLite record with its branch and worktree and picks a safe state to resume
from. Anything it cannot explain sends the run to BLOCKED; it never rebases, resets or
deletes.
"""

from __future__ import annotations

import fcntl
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from devagent.states import TERMINAL, State
from devagent.store import Store, now
from devagent.workspace import Workspace, Workspaces

S = State
_WORKSPACE_STATES = {S.IMPLEMENT, S.VERIFY, S.FIX, S.REVIEW, S.RECORD, S.COMMIT}


class LockHeld(RuntimeError):
    pass


@dataclass
class Lock:
    fd: int
    path: Path
    took_over_stale: bool
    previous_pid: int | None


def _read_pid(fd: int) -> int | None:
    os.lseek(fd, 0, os.SEEK_SET)
    raw = os.read(fd, 4096).decode(errors="replace").strip()
    try:
        return int(json.loads(raw)["pid"]) if raw else None
    except (ValueError, KeyError, TypeError):
        return None


def acquire_lock(path: Path) -> Lock:
    """Exclusive run lock. flock is released by the kernel when the holder dies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        holder = _read_pid(fd)
        os.close(fd)
        raise LockHeld(f"another devagent process holds the run lock (pid {holder})") from None
    previous = _read_pid(fd)
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, os.SEEK_SET)
    os.write(fd, json.dumps({"pid": os.getpid(), "at": now()}).encode())
    os.fsync(fd)
    return Lock(fd, path, previous is not None, previous)


def release(lock: Lock) -> None:
    os.ftruncate(lock.fd, 0)  # an empty file after a clean exit; a pid left behind means a crash
    fcntl.flock(lock.fd, fcntl.LOCK_UN)
    os.close(lock.fd)


def lock_status(path: Path) -> str:
    """'held' (a live process), 'stale' (its holder died), or 'none'."""
    if not path.exists():
        return "none"
    fd = os.open(path, os.O_RDWR)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "held"
        stale = _read_pid(fd) is not None
        fcntl.flock(fd, fcntl.LOCK_UN)
        return "stale" if stale else "none"
    finally:
        os.close(fd)


@dataclass
class ReconcileReport:
    state: State  # the stored state
    target: State  # where the run should continue
    notes: list[str] = field(default_factory=list)


def reconcile(
    store: Store, run_id: str, workspaces: Workspaces, dry_run: bool = False
) -> ReconcileReport:
    run = store.get_run(run_id)
    state = State(run["state"])
    effective = State(run["resume_state"]) if state is S.PAUSED and run["resume_state"] else state
    report = ReconcileReport(state, effective)
    if state in TERMINAL:
        report.notes.append("run is finished")
        return report
    if state is S.BLOCKED:
        report.target = S.ORIENT
        report.notes.append("blocked run restarts at ORIENT after the human fix")
        return _done(store, run_id, report, dry_run)
    if state is S.AWAITING_APPROVAL:
        report.notes.append("waiting for an approval decision")
        return report
    iteration_id, task_id = run["current_iteration_id"], run["current_task_id"]
    if not dry_run and iteration_id:
        _mark_interrupted(store, iteration_id)
    if effective not in _WORKSPACE_STATES or not iteration_id:
        return _done(store, run_id, report, dry_run)
    it = store.get_iteration(iteration_id)
    if not it["worktree_path"]:
        report.target = S.BLOCKED
        report.notes.append(f"state {effective} but the iteration has no workspace")
        return _done(store, run_id, report, dry_run)
    ws = Workspace(Path(it["worktree_path"]), it["branch"], it["base_sha"])
    st = workspaces.inspect(ws, task_id)
    if not st.branch_exists:
        report.target = S.BLOCKED
        report.notes.append(f"work branch {ws.branch} is missing")
        return _done(store, run_id, report, dry_run)
    if workspaces.rev(run["base_branch"]) != it["base_sha"]:
        report.notes.append("base branch moved since the task started; not rebasing")
    lost = False
    if not st.exists:
        report.notes.append(f"worktree missing; recreated {ws.path} from {ws.branch}")
        if not dry_run:
            workspaces.create(task_id, store.get_task(task_id)["title"], run["base_branch"])
        lost = st.trailer_sha is None
    if st.extra_commits > 0:
        report.target = S.BLOCKED
        report.notes.append(f"{st.extra_commits} unexpected commits on {ws.branch}")
        return _done(store, run_id, report, dry_run)
    if st.trailer_sha:
        if effective is not S.COMMIT:
            report.target = S.BLOCKED
            report.notes.append(
                f"task commit {st.trailer_sha[:10]} exists but state is {effective}"
            )
        else:
            report.notes.append(f"task commit {st.trailer_sha[:10]} found; COMMIT will advance")
        return _done(store, run_id, report, dry_run)
    if lost:
        report.target = S.IMPLEMENT
        report.notes.append("uncommitted work was lost with the worktree; redoing RED and GREEN")
        if not dry_run:
            with store.tx():
                store.db.execute(
                    "update task_attempts set status='LOST' where iteration_id=? and phase in"
                    " ('RED','GREEN','FIX') and status='DONE'",
                    (iteration_id,),
                )
        return _done(store, run_id, report, dry_run)
    if effective in (S.IMPLEMENT, S.FIX) and st.dirty:
        # VERIFY needs a GREEN or FIX attempt; a stop between RED and GREEN has none yet,
        # and IMPLEMENT itself then continues at GREEN.
        work_started = store.db.execute(
            "select count(*) from task_attempts where iteration_id=? and phase in ('GREEN','FIX')",
            (iteration_id,),
        ).fetchone()[0]
        if work_started:
            report.target = S.VERIFY
            report.notes.append("uncommitted changes kept; re-entering VERIFY")
        else:
            report.notes.append("uncommitted RED tests kept; IMPLEMENT continues at GREEN")
    return _done(store, run_id, report, dry_run)


def _block_task(store: Store, run_id: str) -> None:
    """A run that reconcile blocks also blocks its task and ends the iteration (A1 review 6)."""
    run = store.get_run(run_id)
    with store.tx():
        if run["current_task_id"]:
            store.set_task(run["current_task_id"], status="BLOCKED")
        if run["current_iteration_id"]:
            store.update_iteration(run["current_iteration_id"], ended_at=now(), outcome="BLOCKED")


def _mark_interrupted(store: Store, iteration_id: str) -> None:
    with store.tx():
        store.db.execute(
            "update agent_sessions set status='INTERRUPTED', ended_at=? where status='RUNNING'"
            " and attempt_id in (select id from task_attempts where iteration_id=?)",
            (now(), iteration_id),
        )
        store.db.execute(
            "update task_attempts set status='INTERRUPTED', ended_at=? where status='RUNNING'"
            " and iteration_id=?",
            (now(), iteration_id),
        )


def _done(store: Store, run_id: str, report: ReconcileReport, dry_run: bool) -> ReconcileReport:
    if not dry_run:
        store.audit(
            "orchestrator",
            "recovery",
            {"state": report.state, "target": report.target, "notes": report.notes},
            run_id=run_id,
        )
    return report


def resume(store: Store, run_id: str, report: ReconcileReport) -> None:
    """Move the run to the reconciled target through allowed transitions only."""
    state, target = report.state, report.target
    if state in TERMINAL or state is S.AWAITING_APPROVAL:
        return
    if state is S.PAUSED:
        store.set_state(run_id, target, "resume after reconcile")
    elif state is S.BLOCKED:
        store.set_state(run_id, S.ORIENT, "resume after human fix")
    elif target is not state:  # crashed inside a live state
        store.set_state(run_id, S.PAUSED, "crash recovery", resume_state=target)
        store.set_state(run_id, target, "resume after reconcile")
    if target is S.BLOCKED and state is not S.BLOCKED:
        _block_task(store, run_id)
    store.update_run(run_id, pid=os.getpid(), stop_requested=0)
