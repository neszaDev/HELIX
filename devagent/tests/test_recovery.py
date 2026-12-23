import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from devagent import orchestrator as orch_mod
from devagent.recovery import LockHeld, acquire_lock, lock_status, reconcile, release, resume
from devagent.runtime.base import Assignment, SessionResult
from devagent.states import State
from tests.conftest import git
from tests.harness import Env


def test_live_lock_refused(tmp_path: Path) -> None:
    lock = acquire_lock(tmp_path / "run.lock")
    with pytest.raises(LockHeld):
        acquire_lock(tmp_path / "run.lock")
    assert lock_status(tmp_path / "run.lock") == "held"
    release(lock)
    assert lock_status(tmp_path / "run.lock") == "none"


def test_stale_lock_taken_over(tmp_path: Path) -> None:
    (tmp_path / "run.lock").write_text(json.dumps({"pid": 999999, "at": "x"}))
    assert lock_status(tmp_path / "run.lock") == "stale"
    lock = acquire_lock(tmp_path / "run.lock")
    assert lock.took_over_stale and lock.previous_pid == 999999
    assert json.loads((tmp_path / "run.lock").read_text())["pid"] == os.getpid()
    release(lock)


class Crash(BaseException):
    """Stands in for a SIGKILL: escapes the orchestrator's error handling, writes nothing."""


def _crash_in(e: Env, phase: str) -> None:
    inner = e.runtime

    class Crasher:
        name = "mock"

        def run(self, a: Assignment) -> SessionResult:
            if a.phase == phase:
                raise Crash
            return inner.run(a)

    e.orch.runtime = Crasher()
    with pytest.raises(Crash):
        e.go()
    e.orch.runtime = inner


def _worktree(e: Env) -> Path:
    return Path(e.q("select worktree_path from iterations")[0][0])


def test_reconcile_dirty_worktree_reverifies(env_factory: Any) -> None:
    e = env_factory()
    e.store.add_task("Crash in green", "")
    _crash_in(e, "GREEN")
    assert e.run_row()["state"] == "IMPLEMENT"
    report = reconcile(e.store, e.run_id, e.ws)
    assert report.target is State.VERIFY
    assert e.q("select count(*) from task_attempts where status='RUNNING'")[0][0] == 0
    assert (
        e.q(
            "select status from agent_sessions where role='developer' order by started_at "
            "desc limit 1"
        )[0][0]
        == "INTERRUPTED"
    )
    resume(e.store, e.run_id, report)
    assert e.go() is State.COMPLETED
    assert len(e.agent_commits()) == 1
    assert e.q("select count(*) from audit_events where kind='recovery'")[0][0] == 1


def test_reconcile_recreates_missing_worktree_and_redoes_lost_work(env_factory: Any) -> None:
    e = env_factory()
    e.store.add_task("Lost worktree", "")
    _crash_in(e, "GREEN")
    shutil.rmtree(_worktree(e))
    report = reconcile(e.store, e.run_id, e.ws)
    assert report.target is State.IMPLEMENT and (_worktree(e) / ".git").exists()
    assert any("recreated" in n for n in report.notes)
    resume(e.store, e.run_id, report)
    assert e.go() is State.COMPLETED
    assert e.q("select count(*) from task_attempts where phase='RED' and status='DONE'")[0][0] == 1


def test_reconcile_commit_already_made_advances(
    env_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    e = env_factory()
    e.store.add_task("Crash after commit", "")

    def crash(name: str) -> None:
        if name == "after_commit":
            raise Crash

    monkeypatch.setattr(orch_mod, "fault_point", crash)
    with pytest.raises(Crash):
        e.go()
    monkeypatch.undo()
    assert e.run_row()["state"] == "COMMIT" and len(e.agent_commits()) == 1
    report = reconcile(e.store, e.run_id, e.ws)
    assert report.target is State.COMMIT
    resume(e.store, e.run_id, report)
    assert e.go() is State.COMPLETED
    assert len(e.agent_commits()) == 1


def test_reconcile_unknown_divergence_blocks(env_factory: Any) -> None:
    e = env_factory()
    e.store.add_task("Someone committed", "")
    _crash_in(e, "GREEN")
    wt = _worktree(e)
    git(wt, "add", "-A")
    git(wt, "commit", "-q", "-m", "manual commit by a human")
    report = reconcile(e.store, e.run_id, e.ws)
    assert report.target is State.BLOCKED and "commits" in report.notes[-1]
    resume(e.store, e.run_id, report)
    assert e.run_row()["state"] == "BLOCKED"


def test_reconcile_missing_branch_blocks(env_factory: Any) -> None:
    e = env_factory()
    e.store.add_task("Branch gone", "")
    _crash_in(e, "GREEN")
    wt = _worktree(e)
    branch = e.q("select branch from iterations")[0][0]
    git(e.repo, "worktree", "remove", "--force", str(wt))
    git(e.repo, "branch", "-D", branch)
    assert reconcile(e.store, e.run_id, e.ws).target is State.BLOCKED


def test_reconcile_records_base_moved(env_factory: Any) -> None:
    e = env_factory()
    e.store.add_task("Base moves", "")
    _crash_in(e, "GREEN")
    (e.repo / "other.txt").write_text("x")
    git(e.repo, "add", "-A")
    git(e.repo, "commit", "-q", "-m", "moved")
    report = reconcile(e.store, e.run_id, e.ws)
    assert any("base branch moved" in n for n in report.notes)
    assert report.target is State.VERIFY


def test_paused_run_resumes_at_resume_state(env_factory: Any) -> None:
    e = env_factory()
    e.store.add_task("Paused", "")
    e.store.update_run(e.run_id, stop_requested=1)
    assert e.go() is State.PAUSED
    report = reconcile(e.store, e.run_id, e.ws)
    assert report.target is State.ORIENT
    resume(e.store, e.run_id, report)
    assert e.run_row()["state"] == "ORIENT"
    assert e.go() is State.COMPLETED


def test_blocked_run_resumes_at_orient(env_factory: Any) -> None:
    e = env_factory()
    (e.repo / "README.md").write_text("dirty\n")
    e.store.add_task("x", "")
    assert e.go() is State.BLOCKED
    git(e.repo, "checkout", "README.md")
    report = reconcile(e.store, e.run_id, e.ws)
    assert report.target is State.ORIENT
    resume(e.store, e.run_id, report)
    assert e.go() is State.COMPLETED


def test_dry_run_changes_nothing(env_factory: Any) -> None:
    e = env_factory()
    e.store.add_task("Dry", "")
    _crash_in(e, "GREEN")
    shutil.rmtree(_worktree(e))
    before = e.q("select count(*) from audit_events")[0][0]
    report = reconcile(e.store, e.run_id, e.ws, dry_run=True)
    assert report.target is State.IMPLEMENT and not _worktree(e).exists()
    assert e.q("select count(*) from audit_events")[0][0] == before


def test_reconcile_after_stop_between_red_and_green_continues_implement(env_factory: Any) -> None:
    e = env_factory()
    e.store.add_task("Stopped after red", "")
    inner = e.runtime

    class Stopper:
        name = "mock"

        def run(self, a: Assignment) -> SessionResult:
            if a.phase == "RED":
                e.store.update_run(e.run_id, stop_requested=1)
            return inner.run(a)

    e.orch.runtime = Stopper()
    assert e.go() is State.PAUSED
    e.orch.runtime = inner
    report = reconcile(e.store, e.run_id, e.ws)
    assert report.target is State.IMPLEMENT
    resume(e.store, e.run_id, report)
    assert e.go() is State.COMPLETED
