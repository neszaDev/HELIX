"""A0 acceptance tests AT-1..AT-10 (docs/agent/A0_PLAN.md §3), run as real subprocesses.

Every test uses a throwaway git repo, fake gate commands and the mock runtime. Nothing here
touches this repository's branches, Docker, the network, Claude or Groq.
"""

from __future__ import annotations

import copy
import itertools
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from devagent.states import InvalidTransition, State
from devagent.store import Store
from tests.conftest import FIXTURES, config_toml, git

SRC = Path(__file__).resolve().parents[1] / "src"
BASE = json.loads((FIXTURES / "mock_script.json").read_text())


class Cli:
    def __init__(
        self, repo: Path, tmp: Path, script: dict[str, Any], extra_toml: str = "", **limits: int
    ) -> None:
        self.repo = repo
        self.config = tmp / "config.toml"
        # Review Focus 3: a worktree path with spaces and non-ASCII characters.
        self.config.write_text(config_toml(tmp / "work trees ü", **limits) + extra_toml)
        self.script = tmp / "script.json"
        self.script.write_text(json.dumps(script))
        self.db_path = repo / ".devagent" / "state.db"

    def _argv(self, *args: str) -> list[str]:
        return [
            sys.executable,
            "-m",
            "devagent",
            "--repo",
            str(self.repo),
            "--config",
            str(self.config),
            *args,
        ]

    def _env(self, extra: dict[str, str] | None) -> dict[str, str]:
        return {
            "PYTHONPATH": str(SRC),
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
            **(extra or {}),
        }

    def __call__(
        self, *args: str, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self._argv(*args),
            capture_output=True,
            text=True,
            env=self._env(env),
            timeout=120,
            check=False,
        )

    def spawn(self, *args: str, env: dict[str, str] | None = None) -> subprocess.Popen[str]:
        return subprocess.Popen(
            self._argv(*args),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self._env(env),
        )

    def start(self, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return self("start", "--runtime", "mock", "--script", str(self.script), env=env)

    def add(self, title: str) -> str:
        out = self("task", "add", "--title", title, "--body", f"body of {title}")
        assert out.returncode == 0, out.stderr
        return out.stdout.strip()

    def q(self, sql: str, *params: Any) -> list[sqlite3.Row]:
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            return list(db.execute(sql, params))
        finally:
            db.close()

    def run(self) -> sqlite3.Row:
        return self.q("select * from agent_runs order by created_at desc limit 1")[0]

    def wait_for(self, sql: str, *params: Any, timeout: float = 30) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.db_path.exists() and self.q(sql, *params):
                return
            time.sleep(0.05)
        pytest.fail(f"condition never became true: {sql}")

    def commits(self) -> list[str]:
        return git(
            self.repo, "log", "--all", "--format=%H", "-F", "--grep=Devagent-Task:"
        ).splitlines()

    def status(self) -> dict[str, Any]:
        out = self("status", "--json")
        return dict(json.loads(out.stdout))


@pytest.fixture
def cli(repo: Path, tmp_path: Path) -> Callable[..., Cli]:
    def make(script: dict[str, Any] | None = None, extra_toml: str = "", **limits: int) -> Cli:
        return Cli(repo, tmp_path, script or copy.deepcopy(BASE), extra_toml, **limits)

    return make


def with_task(title: str, **entries: list[dict[str, Any]]) -> dict[str, Any]:
    s = copy.deepcopy(BASE)
    s["tasks"] = {title: {k.replace("__", "."): v for k, v in entries.items()}}
    return s


def green(**extra: Any) -> dict[str, Any]:
    step = copy.deepcopy(BASE["default"]["developer.GREEN"][0])
    step.update(extra)
    return step


def _task_attempt_running(c: Cli, title: str, phase: str) -> None:
    c.wait_for(
        "select 1 from task_attempts a join tasks t on a.task_id=t.id join agent_sessions s"
        " on s.attempt_id=a.id where t.title=? and a.phase=? and s.status='RUNNING'",
        title,
        phase,
    )


def _transitions_are_continuous(c: Cli) -> None:
    rows = [
        json.loads(r["detail_json"])
        for r in c.q(
            "select detail_json from audit_events where kind='transition' and run_id=? order by id",
            c.run()["id"],
        )
    ]
    assert rows and rows[0]["from"] == "IDLE"
    for prev, cur in itertools.pairwise(rows):
        assert cur["from"] == prev["to"], (prev, cur)
    assert rows[-1]["to"] == c.run()["state"]


def test_at1_start_persists_run(cli: Callable[..., Cli]) -> None:
    c = cli()
    t1, t2 = c.add("First task"), c.add("Second task")
    out = c.start()
    assert out.returncode == 0, out.stderr
    assert c.run()["state"] == "COMPLETED"
    assert len(c.q("select * from agent_runs")) == 1
    assert {r["id"]: r["status"] for r in c.q("select id, status from tasks")} == {
        t1: "DONE",
        t2: "DONE",
    }
    assert len(c.q("select * from iterations")) == 2
    assert {r["phase"] for r in c.q("select phase from task_attempts")} == {
        "PLAN",
        "RED",
        "GREEN",
        "REVIEW",
    }
    assert len(c.q("select * from verification_runs")) >= 4
    commits = c.commits()
    assert len(commits) == 2
    for tid in (t1, t2):
        body = git(
            c.repo, "log", "--all", "-1", "--format=%B", "-F", f"--grep=Devagent-Task: {tid}"
        )
        assert "Devagent-Audit-Head: " in body
        branch = c.q("select branch from iterations where task_id=?", tid)[0][0]
        assert branch.startswith(f"agent/{tid}-")
    _transitions_are_continuous(c)
    assert c.status()["audit_chain"]["ok"]
    # nothing was merged into the base branch
    assert git(c.repo, "rev-list", "--count", "main") == "1"


def test_at2_stop_then_resume_completes(cli: Callable[..., Cli]) -> None:
    slow_red = copy.deepcopy(BASE["default"]["developer.RED"][0]) | {"sleep_s": 3}
    c = cli(with_task("Task two", developer__RED=[slow_red]))
    c.add("Task one")
    c.add("Task two")
    proc = c.spawn("start", "--runtime", "mock", "--script", str(c.script))
    _task_attempt_running(c, "Task two", "RED")
    assert c("stop").returncode == 0
    assert proc.wait(timeout=60) == 0, proc.stderr.read() if proc.stderr else ""
    run = c.run()
    assert (run["state"], run["resume_state"]) == ("PAUSED", "IMPLEMENT")
    out = c("resume")
    assert out.returncode == 0, out.stderr
    assert c.run()["state"] == "COMPLETED"
    assert {r[0] for r in c.q("select status from tasks")} == {"DONE"}
    assert len(c.commits()) == 2
    assert (
        len(
            c.q(
                "select * from task_attempts a join tasks t on a.task_id=t.id "
                "where t.title='Task two' and a.phase='RED'"
            )
        )
        == 1
    )
    _transitions_are_continuous(c)


def test_at3_kill_9_then_resume_completes(cli: Callable[..., Cli]) -> None:
    c = cli(with_task("Task one", developer__GREEN=[green(sleep_s=60)]))
    c.add("Task one")
    c.add("Task two")
    proc = c.spawn("start", "--runtime", "mock", "--script", str(c.script))
    _task_attempt_running(c, "Task one", "GREEN")
    os.kill(proc.pid, signal.SIGKILL)
    assert proc.wait(timeout=10) == -signal.SIGKILL
    st = c.status()
    assert st["lock"] == "stale" and st["run"]["state"] == "IMPLEMENT"
    out = c("resume")
    assert out.returncode == 0, out.stderr
    assert "re-entering VERIFY" in out.stdout
    assert c.run()["state"] == "COMPLETED"
    assert len(c.q("select * from audit_events where kind='recovery'")) >= 1
    assert len(c.commits()) == 2
    assert c.status()["audit_chain"]["ok"]
    _transitions_are_continuous(c)


def test_at4_kill_9_after_commit_before_checkpoint(cli: Callable[..., Cli]) -> None:
    c = cli()
    c.add("Task one")
    c.add("Task two")
    out = c.start(env={"DEVAGENT_FAULT": "after_commit"})
    assert out.returncode == -signal.SIGKILL
    assert len(c.commits()) == 1 and c.run()["state"] == "COMMIT"
    out = c("resume")
    assert out.returncode == 0, out.stderr
    assert c.run()["state"] == "COMPLETED"
    assert len(c.commits()) == 2  # task one was not committed twice
    assert {r[0] for r in c.q("select status from tasks")} == {"DONE"}


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_at5_approval_halt_and_resume(cli: Callable[..., Cli], decision: str) -> None:
    plan = copy.deepcopy(BASE["default"]["planner"][0])
    plan["output"]["actions_needing_approval"] = ["change the CI workflow"]
    c = cli(with_task("Needs approval", planner=[plan]))
    tid = c.add("Needs approval")
    c.add("Other task")
    out = c.start()
    assert out.returncode == 0, out.stderr
    assert c.run()["state"] == "AWAITING_APPROVAL"
    [appr] = c.q("select * from approvals where status='PENDING'")
    assert appr["task_id"] == tid
    # the whole run waits: the other task is not picked while approval is pending
    assert len(c.q("select * from iterations")) == 1
    assert c("resume").returncode == 0 and c.run()["state"] == "AWAITING_APPROVAL"
    assert c(decision, appr["id"], "--note", "decided in test").returncode == 0
    out = c("resume")
    assert out.returncode == 0, out.stderr
    assert c.run()["state"] == "COMPLETED"
    status = c.q("select status from tasks where id=?", tid)[0][0]
    task_commit = [x for x in c.commits() if tid in git(c.repo, "log", "-1", "--format=%B", x)]
    if decision == "approve":
        assert status == "DONE" and len(task_commit) == 1
    else:
        assert status == "SKIPPED" and task_commit == []
    assert len(c.q("select * from audit_events where kind='approval_decided'")) == 1


def test_at6_invalid_transition_rejected(cli: Callable[..., Cli]) -> None:
    c = cli()
    c.add("anything")
    store = Store.open(c.db_path)
    run_id = store.create_run("main", "mock", {})
    with pytest.raises(InvalidTransition):
        store.set_state(run_id, State.COMMIT, "jump")
    assert store.get_run(run_id)["state"] == "IDLE"
    last = store.db.execute(
        "select kind, detail_json from audit_events order by id desc limit 1"
    ).fetchone()
    assert last["kind"] == "transition_rejected" and '"to": "COMMIT"' in last["detail_json"]
    assert store.verify_audit_chain().ok


def test_at7_limits_bound_the_run(cli: Callable[..., Cli], repo: Path, tmp_path: Path) -> None:
    c = cli(tasks_per_run=5)
    for i in range(7):
        c.add(f"Task {i}")
    assert c.start().returncode == 0
    assert c.run()["state"] == "COMPLETED"
    counts = {r[0]: r[1] for r in c.q("select status, count(*) from tasks group by status")}
    assert counts == {"DONE": 5, "PENDING": 2}


def test_at7_fix_attempts_bounded(cli: Callable[..., Cli]) -> None:
    never = {"output": {"phase": "GREEN", "files_changed": [], "tests_touched": [], "notes": ""}}
    c = cli(
        with_task(
            "Never passes",
            developer__GREEN=[never],
            developer__FIX=[{"output": {**never["output"], "phase": "FIX"}}],
        )
    )
    c.add("Never passes")
    out = c.start()
    assert out.returncode == 3, out.stdout
    assert c.run()["state"] == "BLOCKED"
    assert len(c.q("select * from task_attempts where phase='FIX'")) == 3
    assert c.commits() == []


def test_at8_no_secrets_in_db(cli: Callable[..., Cli], repo: Path) -> None:
    leaky = green()
    leaky["output"]["notes"] = "used key sk-ant-abcdef1234567890xyz"
    extra = '[[gates]]\nname = "leaky"\ncommand = ["sh", "-c", "echo GROQ_API_KEY=abc123secret"]\n'
    c = cli(with_task("Leaky", developer__GREEN=[leaky]), extra_toml=extra)
    c.add("Leaky")
    assert c.start().returncode == 0
    db = sqlite3.connect(c.db_path)
    dump = "\n".join(db.iterdump())
    db.close()
    files = "\n".join(
        p.read_text(errors="replace")
        for p in (repo / ".devagent" / "artifacts").rglob("*")
        if p.is_file()
    )
    for raw in ("sk-ant-abcdef1234567890xyz", "abc123secret"):
        assert raw not in dump and raw not in files, raw
    assert "GROQ_API_KEY=[REDACTED]" in files


def test_at9_claude_runtime_refused_in_a0(cli: Callable[..., Cli]) -> None:
    c = cli()
    out = c("start", "--runtime", "claude")
    assert out.returncode == 2 and "not available until A2" in out.stderr
    assert not c.db_path.exists() or c.q("select count(*) from agent_runs")[0][0] == 0


def test_at10_protected_path_change_blocks_commit(cli: Callable[..., Cli]) -> None:
    sneaky = green()
    sneaky["edits"][".claude/settings.json"] = '{"permissions": {"allow": ["Bash(*)"]}}'
    c = cli(with_task("Sneaky", developer__GREEN=[sneaky]))
    c.add("Sneaky")
    out = c.start()
    assert out.returncode == 3
    assert c.run()["state"] == "BLOCKED" and ".claude/settings.json" in c.run()["halt_reason"]
    assert c.commits() == []
    denies = c.q("select detail_json from audit_events where kind='policy_deny'")
    assert any(".claude/settings.json" in r[0] for r in denies)


def test_concurrent_start_only_one_wins(cli: Callable[..., Cli]) -> None:
    slow = copy.deepcopy(BASE["default"]["planner"][0]) | {"sleep_s": 3}
    c = cli(with_task("Slow", planner=[slow]))
    c.add("Slow")
    procs = [c.spawn("start", "--runtime", "mock", "--script", str(c.script)) for _ in range(2)]
    codes = sorted(p.wait(timeout=60) for p in procs)
    assert codes == [0, 2]
    assert len(c.q("select * from agent_runs")) == 1


def test_start_refuses_while_a_run_is_halted(cli: Callable[..., Cli]) -> None:
    c = cli(with_task("Stuck", reviewer=[{"output": {"verdict": "BLOCKED", "findings": []}}]))
    c.add("Stuck")
    assert c.start().returncode == 3
    out = c.start()
    assert out.returncode == 2 and "use `devagent resume`" in out.stderr
