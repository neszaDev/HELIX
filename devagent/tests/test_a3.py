"""A3_PLAN: the bounded loop (`devagent loop`) and artifact pruning (`devagent prune`)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.conftest import git
from tests.test_a1 import seed
from tests.test_cli_e2e import Cli, with_task

BLOCKED_PLAN = {
    "output": {
        "summary": "s",
        "files_to_change": [],
        "tests_to_add": [],
        "change_class": "docs",
        "actions_needing_approval": [],
        "risks": [],
        "blocked_reason": "needs the author",
    }
}


def _loop(c: Cli, *extra: str):  # type: ignore[no-untyped-def]
    return c("loop", "--runtime", "mock", "--script", str(c.script), "--no-discover", *extra)


def _stops(c: Cli) -> list[str]:
    import json

    rows = c.q("select detail_json from audit_events where kind='loop_stop'")
    return [json.loads(r[0])["reason"] for r in rows]


def test_loop_runs_until_no_work_is_left(cli: Callable[..., Cli]) -> None:
    c = cli(tasks_per_run=1)
    c.add("One")
    c.add("Two")
    out = _loop(c, "--max-runs", "5")
    assert out.returncode == 0, out.stderr
    assert c.q("select count(*) from agent_runs")[0][0] == 2
    assert {r[0] for r in c.q("select status from tasks")} == {"DONE"}
    assert _stops(c) == ["no pending tasks"]


def test_loop_is_bounded_by_max_runs(cli: Callable[..., Cli]) -> None:
    c = cli(tasks_per_run=1)
    for title in ("One", "Two", "Three"):
        c.add(title)
    out = _loop(c, "--max-runs", "2")
    assert out.returncode == 0, out.stderr
    assert c.q("select count(*) from agent_runs")[0][0] == 2
    assert c.q("select count(*) from tasks where status='PENDING'")[0][0] == 1
    assert _stops(c) == ["max runs reached (2)"]


def test_a_crash_inside_the_loop_is_resumed_then_the_loop_continues(
    cli: Callable[..., Cli],
) -> None:
    """Review focus 5: the loop holds no state. A kill -9 inside a run leaves that run for
    `devagent resume`; a new loop refuses until then, and after the resume it carries on."""
    import signal

    c = cli(tasks_per_run=1)
    c.add("One")
    c.add("Two")
    args = (
        "loop",
        "--runtime",
        "mock",
        "--script",
        str(c.script),
        "--no-discover",
        "--max-runs",
        "5",
    )
    out = c(*args, env={"DEVAGENT_FAULT": "after_commit"})
    assert out.returncode == -signal.SIGKILL
    assert c.run()["state"] == "COMMIT" and len(c.commits()) == 1
    out = c(*args)
    assert out.returncode == 2 and "devagent resume" in out.stderr
    assert "use `devagent resume`" in _stops(c)[-1]
    assert c.q("select count(*) from agent_runs")[0][0] == 1  # never started over
    out = c("resume")
    assert out.returncode == 0, out.stderr
    assert c.run()["state"] == "COMPLETED" and len(c.commits()) == 1  # not committed twice
    out = c(*args)
    assert out.returncode == 0, out.stderr
    assert _stops(c)[-1] == "no pending tasks"
    assert {r[0] for r in c.q("select status from tasks")} == {"DONE"}
    assert len(c.commits()) == 2 and c.status()["audit_chain"]["ok"]


@pytest.mark.parametrize("bad", [None, "0", "21", "x"])
def test_loop_needs_a_sane_max_runs(cli: Callable[..., Cli], bad: str | None) -> None:
    c = cli()
    c.add("One")
    out = _loop(c, *(["--max-runs", bad] if bad else []))
    assert out.returncode == 2
    assert not c.db_path.exists() or c.q("select count(*) from agent_runs")[0][0] == 0


def test_a_blocked_run_stops_the_loop(cli: Callable[..., Cli]) -> None:
    c = cli(with_task("Blocked", planner=[BLOCKED_PLAN]), tasks_per_run=1)
    c.add("Blocked")
    c.add("Later")
    out = _loop(c, "--max-runs", "5")
    assert out.returncode == 3
    assert c.q("select count(*) from agent_runs")[0][0] == 1
    assert c.q("select status from tasks where title='Later'")[0][0] == "PENDING"
    assert _stops(c) == ["run ended BLOCKED"]


def test_a_paused_run_stops_the_loop(cli: Callable[..., Cli]) -> None:
    c = cli(with_task("Limited", planner=[{"status": "USAGE_LIMIT"}]), tasks_per_run=1)
    c.add("Limited")
    c.add("Later")
    out = _loop(c, "--max-runs", "5")
    assert out.returncode == 0
    assert c.q("select count(*) from agent_runs")[0][0] == 1
    assert c.run()["state"] == "PAUSED" and _stops(c) == ["run ended PAUSED"]


def test_a_live_run_is_never_started_over(cli: Callable[..., Cli]) -> None:
    c = cli(with_task("Limited", planner=[{"status": "USAGE_LIMIT"}]), tasks_per_run=1)
    c.add("Limited")
    _loop(c, "--max-runs", "5")
    out = _loop(c, "--max-runs", "5")  # the PAUSED run must be resumed by a human
    assert out.returncode == 2 and "resume" in out.stderr
    assert c.q("select count(*) from agent_runs")[0][0] == 1


def test_a_dirty_main_checkout_stops_the_loop_untouched(cli: Callable[..., Cli]) -> None:
    c = cli(tasks_per_run=1)
    c.add("One")
    tracked = next(p for p in c.repo.iterdir() if p.is_file() and p.name != ".gitignore")
    tracked.write_text(tracked.read_text() + "user edit\n")
    out = _loop(c, "--max-runs", "3")
    assert out.returncode == 2 and "uncommitted" in out.stderr
    assert c.q("select count(*) from agent_runs")[0][0] == 0
    assert tracked.read_text().endswith("user edit\n")  # never stashed, reset or committed
    assert git(c.repo, "stash", "list") == ""


def test_loop_discovers_work_and_still_stops_at_max_runs(
    cli: Callable[..., Cli], repo: Path
) -> None:
    seed(repo, env_file=False)
    c = cli(tasks_per_run=1)
    out = c("loop", "--runtime", "mock", "--script", str(c.script), "--max-runs", "2")
    assert out.returncode == 0, out.stderr
    assert _stops(c) == ["max runs reached (2)"]
    assert [r[0] for r in c.q("select state from agent_runs")] == ["COMPLETED", "COMPLETED"]
    assert c.q("select count(*) from tasks where source is not null")[0][0] > 1


def _artifact(c: Cli, rel: str, age_days: float) -> Path:
    p = c.repo / ".devagent" / "artifacts" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x" * 10)
    t = time.time() - age_days * 86400
    os.utime(p, (t, t))
    return p


def test_prune_is_a_dry_run_by_default(cli: Callable[..., Cli]) -> None:
    c = cli()
    c.add("One")  # creates the state db
    old = _artifact(c, "r1/sessions/a.json", 40)
    before = c.q("select count(*) from audit_events")[0][0]
    out = c("prune", "--before", time.strftime("%Y-%m-%d"))
    assert out.returncode == 0 and "1 file" in out.stdout and old.exists()
    assert c.q("select count(*) from audit_events")[0][0] == before


def test_prune_apply_removes_only_old_regular_artifact_files(
    cli: Callable[..., Cli], tmp_path: Path
) -> None:
    c = cli()
    c.add("One")
    old = _artifact(c, "r1/sessions/a.json", 40)
    new = _artifact(c, "r2/gates/b.log", 0)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep")
    link = c.repo / ".devagent" / "artifacts" / "r1" / "link.txt"
    link.symlink_to(outside)
    t = time.time() - 40 * 86400
    os.utime(link, (t, t), follow_symlinks=False)
    os.utime(outside, (t, t))
    before = c.q("select count(*) from audit_events")[0][0]
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - 7 * 86400))
    out = c("prune", "--before", cutoff, "--apply")
    assert out.returncode == 0, out.stderr
    assert not old.exists() and new.exists() and outside.read_text() == "keep"
    assert link.is_symlink()  # only regular files are removed
    assert c.q("select count(*) from audit_events")[0][0] == before + 1
    assert c.q("select count(*) from audit_events where kind='prune'")[0][0] == 1
    assert (c.repo / ".devagent" / "state.db").exists()


@pytest.mark.parametrize("args", [[], ["--before", "yesterday"], ["--before", "2026-13-40"]])
def test_prune_needs_a_valid_date(cli: Callable[..., Cli], args: list[str]) -> None:
    c = cli()
    c.add("One")
    old = _artifact(c, "r1/a.json", 400)
    assert c("prune", *args, "--apply").returncode == 2 and old.exists()


def test_prune_keeps_a_live_runs_artifacts(cli: Callable[..., Cli]) -> None:
    c = cli(with_task("Limited", planner=[{"status": "USAGE_LIMIT"}]), tasks_per_run=1)
    c.add("Limited")
    _loop(c, "--max-runs", "1")
    run = c.run()
    assert run["state"] == "PAUSED"
    live = _artifact(c, f"{run['id']}/sessions/x.json", 40)
    dead = _artifact(c, "finished-run/sessions/y.json", 40)
    assert c("prune", "--before", time.strftime("%Y-%m-%d"), "--apply").returncode == 0
    assert live.exists() and not dead.exists()
