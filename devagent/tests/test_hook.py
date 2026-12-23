import json
import subprocess
import sys
from pathlib import Path

import pytest

from devagent.hook import pretooluse
from devagent.store import Store

SRC = Path(__file__).resolve().parents[1] / "src"


@pytest.fixture
def env(tmp_path: Path) -> tuple[Path, Store, str]:
    wt = tmp_path / "wt"
    wt.mkdir()
    store = Store.open(tmp_path / "state.db")
    tid = store.add_task("t", "")
    return wt, store, tid


def _call(env: tuple[Path, Store, str], tool: str, **inp: object) -> tuple[int, str]:
    wt, store, tid = env
    return pretooluse(json.dumps({"tool_name": tool, "tool_input": inp}), wt, store, tid)


def test_hook_denies_env_read_exit_2(env: tuple[Path, Store, str]) -> None:
    code, msg = _call(env, "Read", file_path="env/.env")
    assert code == 2 and "env" in msg


def test_hook_allows_in_worktree_edit_exit_0(env: tuple[Path, Store, str]) -> None:
    wt = env[0]
    assert _call(env, "Edit", file_path=str(wt / "a.py"), old_string="", new_string="x")[0] == 0
    assert _call(env, "Write", file_path="b.py", content="x")[0] == 0
    assert _call(env, "Bash", command="uv run pytest -q")[0] == 0
    assert _call(env, "Grep", pattern="x")[0] == 0


def test_hook_denies_protected_unless_approved(env: tuple[Path, Store, str]) -> None:
    _, store, tid = env
    assert _call(env, "Write", file_path=".claude/settings.json", content="{}")[0] == 2
    aid = store.add_approval(tid, "edit", "r", scope=[".claude/settings.json"])
    store.decide_approval(aid, approve=True, by="human", note="")
    assert _call(env, "Write", file_path=".claude/settings.json", content="{}")[0] == 0


def test_hook_denies_unsafe_bash_and_glob(env: tuple[Path, Store, str]) -> None:
    assert _call(env, "Bash", command="git push")[0] == 2
    assert _call(env, "Glob", pattern="../**/*")[0] == 2
    assert _call(env, "Grep", pattern="x", path="/etc")[0] == 2


def test_hook_denies_network_and_unknown_tools(env: tuple[Path, Store, str]) -> None:
    for tool in ("WebFetch", "WebSearch", "SomethingNew"):
        assert _call(env, tool, url="https://example.com")[0] == 2


def test_hook_audits_decision(env: tuple[Path, Store, str]) -> None:
    _, store, tid = env
    _call(env, "Read", file_path="env/.env")
    _call(env, "Read", file_path="ok.txt")
    kinds = [
        r["kind"]
        for r in store.db.execute(
            "select kind from audit_events where actor='hook' and task_id=? order by id", (tid,)
        )
    ]
    assert kinds == ["policy_deny", "policy_allow"]


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not json",
        "[]",
        '{"tool_name": 3}',
        '{"tool_name": "Read", "tool_input": "x"}',
        '{"tool_name": "Read", "tool_input": {}}',
    ],
)
def test_hook_malformed_input_denies(env: tuple[Path, Store, str], raw: str) -> None:
    wt, store, tid = env
    assert pretooluse(raw, wt, store, tid)[0] == 2


def test_hook_cli_exit_code_and_stderr(env: tuple[Path, Store, str], tmp_path: Path) -> None:
    wt, _, tid = env
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "devagent",
            "hook",
            "pretooluse",
            "--worktree",
            str(wt),
            "--db",
            str(tmp_path / "state.db"),
            "--task",
            tid,
        ],
        input=json.dumps({"tool_name": "Read", "tool_input": {"file_path": "env/.env"}}),
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"},
        check=False,
    )
    assert proc.returncode == 2 and "env" in proc.stderr
