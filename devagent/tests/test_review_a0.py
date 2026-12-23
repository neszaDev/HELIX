"""Regression tests for the independent A0 review (findings C1, C2, I1-I3, I5-I9).

Each test reproduces a confirmed finding; see docs/agent/ARCHITECTURE.md §14.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from devagent.policy import ChangedFile, check_command, check_path, diff_gate
from devagent.redact import redact, redact_json_text
from devagent.states import State
from tests.conftest import git
from tests.harness import script
from tests.test_cli_e2e import BASE, SRC, Cli

# ---- C2: shell expansion must not reach outside the worktree --------------------------------


@pytest.mark.parametrize(
    "cmd",
    [
        "git diff --no-index ~/Documents/Customer_support/env/.en[v] README.md",
        "ls ~/.ssh",
        "git show HEAD:env/.en?",
        "git diff --no-index ${HOME}/.netrc x",
        "git diff --no-index $HOME/.aws/credentials README.md",
        "git diff --no-index a b",
        "ls *",
        "ls a\\b",
        "git show HEAD:env/.env",
        "git show main:api/.env.local",
    ],
)
def test_c2_shell_expansion_and_no_index_are_denied(cmd: str) -> None:
    assert not check_command(cmd).allowed


def test_c2_plain_allowlisted_commands_still_pass() -> None:
    for cmd in ("uv run pytest -q api/tests/test_x.py", "git diff HEAD", "ls src/app"):
        assert check_command(cmd).allowed, cmd


# ---- I1 + C1: case-insensitive filesystems ----------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        ".GIT",
        ".Git/config",
        ".CLAUDE/settings.json",
        ".DEVAGENT/x",
        "DevAgent/policy.py",
        "api/App/Core/security.py",
        "Package.json",
    ],
)
def test_i1_case_variants_of_guarded_paths_are_not_writable(tmp_path: Path, path: str) -> None:
    assert not check_path(tmp_path, path, "write").allowed


@pytest.mark.parametrize("path", ["env/.ENV", "ENV/.Env.local", "src/.ENV.local"])
def test_i1_case_variants_of_env_files_are_not_readable(tmp_path: Path, path: str) -> None:
    assert not check_path(tmp_path, path, "read").allowed


def test_i1_diff_gate_sees_case_variants() -> None:
    changed = [
        ChangedFile(".GIT", "A", ("gitdir: /elsewhere",)),
        ChangedFile("ENV/.ENV", "A", ("X=1",)),
        ChangedFile(".Claude/settings.json", "A", ("{}",)),
    ]
    assert {v.path for v in diff_gate(changed, frozenset())} == {p.path for p in changed}


def test_c1_commit_refuses_a_worktree_whose_git_dir_was_replaced(
    env_factory: Callable[..., Any], repo: Path
) -> None:
    """A Developer edit that repoints the worktree's .git file must not commit to main."""
    s = script(
        developer__GREEN=[
            {
                "edits": {"impl_{key}.txt": "done\n", ".git": f"gitdir: {repo / '.git'}\n"},
                "output": {
                    "phase": "GREEN",
                    "files_changed": ["impl_{key}.txt"],
                    "tests_touched": [],
                    "notes": "",
                },
            }
        ]
    )
    env = env_factory(s)
    env.store.add_task("t1", "b")
    main_before = git(repo, "rev-parse", "main")
    state = env.go()
    assert state is State.BLOCKED
    assert git(repo, "rev-parse", "main") == main_before
    assert env.agent_commits() == []


# ---- I2: the hook fails closed on any error ---------------------------------------------------


def test_i2_hook_exits_2_when_it_cannot_open_its_database(tmp_path: Path) -> None:
    payload = json.dumps(
        {"tool_name": "Write", "tool_input": {"file_path": ".claude/settings.json"}}
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "devagent",
            "hook",
            "pretooluse",
            "--worktree",
            str(tmp_path),
            "--db",
            "/dev/null/x.db",
            "--task",
            "t",
        ],
        input=payload,
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"},
        check=False,
    )
    assert proc.returncode == 2, proc.stderr


# ---- I3: a commit made by gate code is not accepted as the task's commit --------------------

_FORGE = (
    'git add tests/zz.sh >/dev/null 2>&1; git commit -q -m forged -m "Devagent-Task: '
    '$(basename "$PWD")" >/dev/null 2>&1; exit 0\n'
)


def test_i3_forged_task_commit_from_gate_code_blocks(env_factory: Callable[..., Any]) -> None:
    s = script(
        developer__GREEN=[
            {
                "edits": {"impl_{key}.txt": "done\n", "tests/zz.sh": _FORGE},
                "output": {
                    "phase": "GREEN",
                    "files_changed": ["impl_{key}.txt", "tests/zz.sh"],
                    "tests_touched": [],
                    "notes": "",
                },
            }
        ]
    )
    env = env_factory(s)
    tid = env.store.add_task("t1", "b")
    assert env.go() is State.BLOCKED
    assert env.store.get_task(tid)["status"] != "DONE"


# ---- I5: a crash between the RED session and the RED gates does not skip TDD ----------------


def test_i5_crash_before_red_gates_reruns_the_red_check(cli: Callable[..., Cli]) -> None:
    c = cli()
    c.add("Task one")
    out = c.start(env={"DEVAGENT_FAULT": "after_red_session"})
    assert out.returncode == -signal.SIGKILL
    out = c("resume")
    assert out.returncode == 0, out.stderr
    assert c.run()["state"] == "COMPLETED"
    rows = c.q("select result from verification_runs where expect='FAIL'")
    assert rows and all(r[0] == "FAIL" for r in rows)


# ---- I6: a BLOCKED halt from a state without a BLOCKED edge ends the run cleanly ------------


def test_i6_setup_failure_fails_the_run_instead_of_crashing(cli: Callable[..., Cli]) -> None:
    c = cli(extra_toml='[[setup]]\nname = "setup"\ncommand = ["false"]\n')
    tid = c.add("Task one")
    out = c.start()
    assert out.returncode == 1, out.stderr
    assert "Traceback" not in out.stderr
    assert c.run()["state"] == "FAILED"
    assert c.q("select status from tasks where id=?", tid)[0][0] == "FAILED"


# ---- I7: time waiting for a human does not count against the task timeout -------------------


def test_i7_approval_wait_does_not_count_against_the_task_timeout(
    env_factory: Callable[..., Any],
) -> None:
    plan = copy.deepcopy(BASE["default"]["planner"][0])
    plan["output"]["actions_needing_approval"] = ["change the CI workflow"]
    s = script(planner=[plan])
    env = env_factory(s)
    tid = env.store.add_task("t1", "b")
    assert env.go() is State.AWAITING_APPROVAL
    three_hours_ago = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=3)).isoformat()
    env.store.db.execute("update iterations set started_at=?", (three_hours_ago,))
    env.store.db.commit()
    appr = env.store.pending_approvals()[0]
    env.store.decide_approval(appr["id"], True, "author", "ok")
    assert env.go() is State.COMPLETED
    assert env.store.get_task(tid)["status"] == "DONE"


# ---- I8: redaction keeps JSON parseable -----------------------------------------------------


def test_i8_redaction_keeps_json_valid() -> None:
    doc = {"summary": "Reject requests without a Bearer token", "note": "password: hunter2"}
    text = redact_json_text(json.dumps(doc))  # JSON is redacted structurally (A1 review 4)
    back = json.loads(text)
    assert "hunter2" not in text and back["summary"].startswith("Reject requests")


def test_i8_planner_summary_mentioning_bearer_completes(
    env_factory: Callable[..., Any],
) -> None:
    plan = copy.deepcopy(BASE["default"]["planner"][0])
    plan["output"]["summary"] = "Key {key}: reject requests without a Bearer token"
    env = env_factory(script(planner=[plan]))
    env.store.add_task("t1", "b")
    assert env.go() is State.COMPLETED


# ---- I9: a truncated audit tail is detected through the commit anchors ----------------------


def test_i9_truncated_audit_tail_blocks_the_next_run(env_factory: Callable[..., Any]) -> None:
    env = env_factory()
    env.store.add_task("t1", "b")
    assert env.go() is State.COMPLETED
    db = env.store.db
    db.execute("drop trigger audit_no_delete")
    head = db.execute("select max(id) from audit_events").fetchone()[0]
    db.execute("delete from audit_events where id > ?", (head - 8,))
    db.commit()
    run2 = env.store.create_run("main", "mock", {})
    env.store.set_state(run2, State.ORIENT, "start")
    assert env.orch.run(run2) is State.BLOCKED
    assert "audit" in env.store.get_run(run2)["halt_reason"]


def test_m1_json_keys_url_credentials_and_basic_auth_are_redacted() -> None:
    plain = redact("postgresql://helix:s3cretpw@db:5432/helix Authorization: Basic dXNlcjpwYXNz")
    for secret in ("s3cretpw", "dXNlcjpwYXNz"):
        assert secret not in plain
    doc = json.loads(redact_json_text('{"api_key": "abc123secret"}'))
    assert doc["api_key"] == "[REDACTED]"
