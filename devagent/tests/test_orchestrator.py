import copy
from typing import Any

import pytest

from devagent.config import Config, Gate
from devagent.runtime.base import Assignment, SessionResult
from devagent.states import State
from tests.conftest import git
from tests.harness import BASE, dev, script


def test_happy_path_one_task_reaches_completed(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory()
    tid = e.store.add_task("Task one", "do it")
    assert e.go() is State.COMPLETED
    assert e.store.get_task(tid)["status"] == "DONE"
    phases = [r["phase"] for r in e.q("select phase from task_attempts order by started_at")]
    assert phases == ["PLAN", "RED", "GREEN", "REVIEW"]
    red = e.q(
        "select result, expect from verification_runs where gate='new-tests' and expect='FAIL'"
    )
    assert [tuple(r) for r in red] == [("FAIL", "FAIL")]
    assert len(e.agent_commits()) == 1
    body = git(e.repo, "log", "--all", "-1", "--format=%B", "-F", "--grep=Devagent-Task:")
    assert f"Devagent-Task: {tid}" in body and "Devagent-Audit-Head: " in body
    assert e.store.verify_audit_chain().ok
    assert e.q("select count(*) from artifacts where kind='report'")[0][0] == 1


def test_fix_loop_recovers(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(script(developer__GREEN=[dev("GREEN")]))
    e.store.add_task("Needs a fix", "")
    assert e.go() is State.COMPLETED
    assert e.q("select count(*) from task_attempts where phase='FIX'")[0][0] == 1


def test_fix_loop_bounded_by_limit(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(script(developer__GREEN=[dev("GREEN")], developer__FIX=[dev("FIX")]))
    tid = e.store.add_task("Never fixed", "")
    assert e.go() is State.BLOCKED
    assert e.q("select count(*) from task_attempts where phase='FIX'")[0][0] == 3
    assert e.store.get_task(tid)["status"] == "BLOCKED"
    assert "fix attempts" in e.run_row()["halt_reason"]
    assert e.agent_commits() == []


def test_red_that_passes_blocks_task(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(script(developer__RED=[dev("RED", {"tests/t_{key}.sh": "exit 0\n"})]))
    e.store.add_task("Weak test", "")
    assert e.go() is State.BLOCKED
    assert "RED" in e.run_row()["halt_reason"]


def test_review_high_finding_forces_fix(env_factory) -> None:  # type: ignore[no-untyped-def]
    high = {
        "output": {
            "verdict": "APPROVED",
            "findings": [{"severity": "HIGH", "file": "impl.txt", "line": 1, "summary": "bad"}],
        }
    }
    ok = {"output": {"verdict": "APPROVED", "findings": []}}
    e = env_factory(script(reviewer=[high, ok]))
    e.store.add_task("Reviewed", "")
    assert e.go() is State.COMPLETED
    assert e.q("select count(*) from task_attempts where phase='FIX'")[0][0] == 1
    assert e.q("select count(*) from review_findings where severity='HIGH'")[0][0] == 1


def test_review_blocked_verdict_blocks(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(script(reviewer=[{"output": {"verdict": "BLOCKED", "findings": []}}]))
    e.store.add_task("Reviewer blocks", "")
    assert e.go() is State.BLOCKED


def _ask_first() -> dict[str, Any]:
    s = copy.deepcopy(BASE)
    s["default"]["planner"][0]["output"]["actions_needing_approval"] = ["edit the CI workflow"]
    return s


def test_ask_first_task_halts_awaiting_approval_then_completes(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(_ask_first())
    tid = e.store.add_task("Needs approval", "")
    e.store.add_task("Second task", "")
    assert e.go() is State.AWAITING_APPROVAL
    assert e.store.get_task(tid)["status"] == "AWAITING_APPROVAL"
    [appr] = e.store.pending_approvals()
    assert e.go() is State.AWAITING_APPROVAL  # still pending: no other task is picked
    assert e.q("select count(*) from iterations")[0][0] == 1
    e.store.decide_approval(appr["id"], approve=True, by="human", note="ok")
    assert e.go() is State.AWAITING_APPROVAL  # second task asks too (same script)
    assert e.store.get_task(tid)["status"] == "DONE"


def test_rejected_approval_skips_task(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(_ask_first())
    tid = e.store.add_task("Rejected", "")
    assert e.go() is State.AWAITING_APPROVAL
    [appr] = e.store.pending_approvals()
    e.store.decide_approval(appr["id"], approve=False, by="human", note="no")
    assert e.go() is State.COMPLETED
    assert e.store.get_task(tid)["status"] == "SKIPPED"
    assert e.agent_commits() == []


def test_never_task_blocks(env_factory) -> None:  # type: ignore[no-untyped-def]
    s = copy.deepcopy(BASE)
    s["default"]["planner"][0]["output"]["actions_needing_approval"] = ["deploy to production"]
    e = env_factory(s)
    tid = e.store.add_task("Deploy", "")
    assert e.go() is State.BLOCKED
    assert e.store.get_task(tid)["tier"] == "NEVER"
    assert e.q("select count(*) from iterations where worktree_path is not null")[0][0] == 0


def test_task_limit_completes_run(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(tasks_per_run=2)
    for i in range(3):
        e.store.add_task(f"Task {i}", "")
    assert e.go() is State.COMPLETED
    assert e.store.task_counts() == {"DONE": 2, "PENDING": 1}
    assert (
        "limit"
        in (
            e.q(
                "select detail_json from audit_events where kind='transition' "
                "order by id desc limit 1"
            )[0][0]
        )
    )


def test_usage_limit_pauses_without_retry(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(script(planner=[{"status": "USAGE_LIMIT"}]))
    e.store.add_task("Quota", "")
    assert e.go() is State.PAUSED
    assert e.run_row()["resume_state"] == "PLAN"
    assert e.q("select count(*) from agent_sessions")[0][0] == 1


def test_invalid_output_retried_once_then_blocks(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(script(planner=[{"raw_output": "not json"}]))
    e.store.add_task("Bad output", "")
    assert e.go() is State.BLOCKED
    assert e.q("select count(*) from agent_sessions where status='INVALID_OUTPUT'")[0][0] == 2


def test_schema_invalid_output_is_invalid(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(script(planner=[{"output": {"summary": "missing fields"}}]))
    e.store.add_task("Schema", "")
    assert e.go() is State.BLOCKED
    assert e.q("select count(*) from agent_sessions where status='INVALID_OUTPUT'")[0][0] == 2


def test_transient_error_retried_once_then_succeeds(env_factory) -> None:  # type: ignore[no-untyped-def]
    s = copy.deepcopy(BASE)
    s["default"]["planner"] = [{"raise": "connection reset"}, s["default"]["planner"][0]]
    e = env_factory(s)
    e.store.add_task("Flaky", "")
    assert e.go() is State.COMPLETED
    assert [
        r[0]
        for r in e.q("select status from agent_sessions where role='planner' order by started_at")
    ] == ["ERROR", "OK"]


def test_timeout_is_not_retried(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(script(planner=[{"sleep_s": 2}]), session_timeout_s=1)
    e.store.add_task("Slow", "")
    assert e.go() is State.BLOCKED
    assert e.q("select status from agent_sessions")[0][0] == "TIMEOUT"


def test_stop_requested_pauses_at_next_step(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory()
    e.store.add_task("Stopped", "")
    e.store.update_run(e.run_id, stop_requested=1)
    assert e.go() is State.PAUSED
    assert e.run_row()["resume_state"] == "ORIENT" and e.run_row()["stop_requested"] == 0


def test_stop_during_red_keeps_progress_and_resumes_at_green(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory()
    e.store.add_task("Stop mid implement", "")
    inner = e.runtime

    class Stopper:
        name = "mock"

        def run(self, a: Assignment) -> SessionResult:
            if a.phase == "RED":
                e.store.update_run(e.run_id, stop_requested=1)
            return inner.run(a)

    e.orch.runtime = Stopper()
    assert e.go() is State.PAUSED
    assert e.run_row()["resume_state"] == "IMPLEMENT"
    e.store.set_state(e.run_id, State.IMPLEMENT, "resume")
    assert e.go() is State.COMPLETED
    assert e.q("select count(*) from task_attempts where phase='RED'")[0][0] == 1


def test_unverified_gate_blocks(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory()
    e.orch.config = Config(
        **{
            **e.config.__dict__,
            "gates": (*e.config.gates, Gate("needs-docker", ("definitely-missing-binary-xyz",))),
        }
    )
    e.store.add_task("No docker", "")
    assert e.go() is State.BLOCKED
    assert "UNVERIFIED" in e.run_row()["halt_reason"]
    assert e.agent_commits() == []


def test_sessions_per_run_limit_blocks(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(sessions_per_run=2)
    e.store.add_task("Too many sessions", "")
    assert e.go() is State.BLOCKED
    assert "sessions_per_run" in e.run_row()["halt_reason"]


def test_protected_path_change_blocks_commit(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(
        script(
            developer__GREEN=[
                dev("GREEN", {"impl_{key}.txt": "done\n", ".claude/settings.json": "{}"})
            ]
        )
    )
    e.store.add_task("Sneaky", "")
    assert e.go() is State.BLOCKED
    assert e.q("select count(*) from audit_events where kind='policy_deny'")[0][0] == 1
    assert e.agent_commits() == []


def test_dirty_main_checkout_blocks_at_orient(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory()
    (e.repo / "README.md").write_text("uncommitted\n")
    e.store.add_task("x", "")
    assert e.go() is State.BLOCKED
    assert "uncommitted" in e.run_row()["halt_reason"]


def test_broken_audit_chain_blocks_at_orient(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory()
    e.store.db.execute("drop trigger audit_no_update")
    e.store.db.execute("update audit_events set kind='forged' where id=1")
    e.store.add_task("x", "")
    assert e.go() is State.BLOCKED
    assert "audit" in e.run_row()["halt_reason"]


def test_internal_error_fails_run(env_factory, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    e = env_factory()
    tid = e.store.add_task("Boom", "")

    def boom(*a: Any, **k: Any) -> Any:
        raise OSError("disk full")

    monkeypatch.setattr(e.ws, "create", boom)
    assert e.go() is State.FAILED
    assert e.store.get_task(tid)["status"] == "FAILED"
    assert "disk full" in e.run_row()["halt_reason"]
