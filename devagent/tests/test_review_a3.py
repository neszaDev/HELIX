"""Regression tests for the independent review of A3 (loop and prune).

M1: the inline diff was cut at 60k characters without saying so. M2: prune took no lock and
accepted a future date. M3: prune deleted registered evidence (plan, diff, report). M4: stop
reasons without a test. L5: refused stops were not audited. L6: the diff artifact went through
the JSON redactor, which strips context-line spaces. L7: prune created a state db.
"""

from __future__ import annotations

import copy
import json
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from devagent.orchestrator import DIFF_CHARS
from devagent.recovery import acquire_lock, release
from tests.test_a1 import Recording
from tests.test_a3 import _artifact, _loop, _stops
from tests.test_cli_e2e import BASE, Cli, green, with_task


def test_m1_a_diff_too_large_to_review_blocks(cli: Callable[..., Cli]) -> None:
    big = green()
    big["edits"]["big.txt"] = "x\n" * (DIFF_CHARS // 2 + 10)
    c = cli(with_task("Huge", developer__GREEN=[big]))
    c.add("Huge")
    assert c.start().returncode == 3
    assert "too large" in c.run()["halt_reason"] and c.commits() == []


def test_l6_inline_diff_keeps_context_lines(env_factory: Callable[..., Any], repo: Path) -> None:
    from tests.conftest import git

    (repo / "ctx.txt").write_text(" 1\n 2\n 3\n")
    git(repo, "add", "ctx.txt")
    git(repo, "commit", "-q", "-m", "ctx")
    s = copy.deepcopy(BASE)
    s["default"]["developer.GREEN"][0]["edits"]["ctx.txt"] = " 1\n 2\n changed\n"
    env = env_factory(s)
    env.store.add_task("Context", "")
    env.orch.runtime = rec = Recording(env.runtime)
    env.go()
    [review] = [a for a in rec.seen if a.role == "reviewer"]
    assert "\n  1\n  2\n" in review.inputs["diff"]  # the context lines keep their leading space


def test_m2_prune_refuses_a_future_date(cli: Callable[..., Cli]) -> None:
    c = cli()
    c.add("One")
    keep = _artifact(c, "r1/sessions/a.json", 1)
    assert c("prune", "--before", "2099-01-01", "--apply").returncode == 2 and keep.exists()


def test_m2_prune_refuses_while_a_run_holds_the_lock(cli: Callable[..., Cli]) -> None:
    c = cli()
    c.add("One")
    old = _artifact(c, "r1/sessions/a.json", 40)
    lock = acquire_lock(c.repo / ".devagent" / "run.lock")
    try:
        out = c("prune", "--before", time.strftime("%Y-%m-%d"), "--apply")
    finally:
        release(lock)
    assert out.returncode == 2 and old.exists()


def test_m3_prune_keeps_registered_evidence(cli: Callable[..., Cli]) -> None:
    c = cli()
    c.add("One")
    assert c.start().returncode == 0
    evidence = [Path(r[0]) for r in c.q("select path from artifacts")]
    assert evidence
    for p in evidence:
        t = time.time() - 40 * 86400
        import os

        os.utime(p, (t, t))
    out = c("prune", "--before", time.strftime("%Y-%m-%d"), "--apply")
    assert out.returncode == 0 and all(p.exists() for p in evidence)
    [detail] = [
        json.loads(r[0]) for r in c.q("select detail_json from audit_events where kind='prune'")
    ]
    assert "runs" in detail


def test_m4_awaiting_approval_stops_the_loop(cli: Callable[..., Cli]) -> None:
    plan = copy.deepcopy(BASE["default"]["planner"][0])
    plan["output"]["actions_needing_approval"] = ["change the CI workflow"]
    c = cli(with_task("Needs approval", planner=[plan]), tasks_per_run=1)
    c.add("Needs approval")
    c.add("Later")
    _loop(c, "--max-runs", "5")
    assert c.q("select count(*) from agent_runs")[0][0] == 1
    assert _stops(c) == ["run ended AWAITING_APPROVAL"]


def test_m4_l5_a_broken_audit_chain_stops_the_loop_and_is_audited(cli: Callable[..., Cli]) -> None:
    c = cli(tasks_per_run=1)
    c.add("One")
    db = sqlite3.connect(c.db_path)
    db.execute("drop trigger audit_no_update")  # what tampering outside devagent would do
    db.execute("update audit_events set detail_json='{\"tampered\": true}' where rowid=1")
    db.commit()
    db.close()
    out = _loop(c, "--max-runs", "3")
    assert out.returncode == 2 and "audit" in out.stderr
    assert c.q("select count(*) from agent_runs")[0][0] == 0


def test_l5_a_dirty_checkout_stop_is_audited(cli: Callable[..., Cli]) -> None:
    c = cli(tasks_per_run=1)
    c.add("One")
    tracked = next(p for p in c.repo.iterdir() if p.is_file() and p.name != ".gitignore")
    tracked.write_text(tracked.read_text() + "user edit\n")
    assert _loop(c, "--max-runs", "3").returncode == 2
    assert any("uncommitted" in r for r in _stops(c))


def test_l7_prune_without_state_creates_nothing(cli: Callable[..., Cli]) -> None:
    c = cli()
    out = c("prune", "--before", time.strftime("%Y-%m-%d"), "--apply")
    assert out.returncode == 0 and not (c.repo / ".devagent").exists()
