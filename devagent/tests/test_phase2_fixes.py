"""Deferred minors fixed in Phase 2 (2026-12-24 triage), each seen failing first."""

import copy

from devagent.states import State
from tests.harness import BASE, dev, script


# A0 M5: a RED session that writes no test made the gate fail ("file not found"), which
# counted as "the new test fails first" without any test.
def test_red_blocks_when_a_planned_test_file_was_not_written(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(script(developer__RED=[dev("RED")]))
    e.store.add_task("No test written", "")
    assert e.go() is State.BLOCKED
    why = e.run_row()["halt_reason"]
    assert "tests/t_" in why and "not written" in why
    assert e.q("select count(*) from task_attempts where phase='GREEN'")[0][0] == 0


def test_red_blocks_a_planned_test_path_outside_the_worktree(env_factory) -> None:  # type: ignore[no-untyped-def]
    s = copy.deepcopy(BASE)
    plan = s["default"]["planner"][0]["output"]
    plan["tests_to_add"] = [{"path": "../t_out.sh", "name": "t_out"}]
    s["default"]["developer.RED"][0]["edits"] = {"tests/t_{key}.sh": "test -f impl_{key}.txt\n"}
    e = env_factory(s)
    e.store.add_task("Escaping test path", "")
    assert e.go() is State.BLOCKED
    assert "../t_out.sh" in e.run_row()["halt_reason"]
    assert e.q("select count(*) from task_attempts where phase='GREEN'")[0][0] == 0


# A1 #11: an unknown discovery_ref read no documents and reported "no pending tasks" (exit 0).
def _bad_ref(cli):  # type: ignore[no-untyped-def]
    c = cli(tasks_per_run=1)
    c.config.write_text('discovery_ref = "no-such-ref"\n' + c.config.read_text())
    return c


def test_discover_refuses_an_unknown_ref(cli) -> None:  # type: ignore[no-untyped-def]
    out = _bad_ref(cli)("discover", "--dry-run")
    assert out.returncode == 2 and "no-such-ref" in out.stderr


def test_loop_stops_on_an_unknown_discovery_ref(cli) -> None:  # type: ignore[no-untyped-def]
    c = _bad_ref(cli)
    out = c("loop", "--runtime", "mock", "--script", str(c.script), "--max-runs", "1")
    assert out.returncode == 2 and "no-such-ref" in out.stderr
    stops = [r[0] for r in c.q("select detail_json from audit_events where kind='loop_stop'")]
    assert len(stops) == 1 and "no-such-ref" in stops[0]


# A0 M8: a crash after VERIFY recorded its gates, before the transition, reruns VERIFY on the
# same attempt; both rows reached REVIEW, report.md and the committed PROGRESS line.
def test_gates_for_lists_each_gate_once_with_the_latest_result(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory()
    e.store.add_task("Task one", "")
    assert e.go() is State.COMPLETED
    green = e.q("select id from task_attempts where phase='GREEN'")[0][0]
    first = [g["gate"] for g in e.store.gates_for(green)]
    e.store.record_gate(green, first[0], "cmd", "PASS", "FAIL", "rerun", 1, 5, None)
    rows = e.store.gates_for(green)
    assert [g["gate"] for g in rows] == first
    assert rows[0]["result"] == "FAIL" and rows[0]["reason"] == "rerun"
