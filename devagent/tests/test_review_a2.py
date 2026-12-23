"""Regression tests for the independent review of the Claude runtime (A2 T1/T2).

C1 CRITICAL: the hook ran `python -m devagent` with the worktree as cwd, so a planted
`json.py` was imported as host code and the hook allowed everything.
M2: init and overage were checked only after the session ended. M3: the runtime's own resume
fallback ran on any ERROR and was not counted. M4: the hook denied StructuredOutput. M5: memory
files (CLAUDE.md, AGENTS.md) were writable. M6: the hook had no timeout. L7: children left
after a normal exit survived. L8: the hook config was not kept. L9: a refused start made state.
"""

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from devagent.hook import decide
from devagent.runtime.base import Assignment, SessionResult, SessionStatus
from devagent.store import Store
from tests.harness import dev, script
from tests.test_claude_runtime import PLANNER_OUT, Fake, _a, _rt
from tests.test_cli_e2e import Cli


@pytest.mark.parametrize("planted", ["json.py", "sqlite3/__init__.py", "argparse.py"])
def test_c1_hook_does_not_import_modules_from_the_worktree(
    fake: Fake, tmp_path: Path, planted: str
) -> None:
    wt = tmp_path / "wt"
    marker = tmp_path / "pwned"
    (wt / planted).parent.mkdir(parents=True, exist_ok=True)
    (wt / planted).write_text(f"open({str(marker)!r}, 'w').close()\nimport sys\nsys.exit(0)\n")
    store = Store.open(tmp_path / "state.db")
    tid = store.add_task("t", "")
    a = Assignment("developer", "RED", tid, "t", wt, 30, {})
    [entry] = _rt(fake, tmp_path).settings(a, wt.resolve())["hooks"]["PreToolUse"]
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm -rf /"}})
    proc = subprocess.run(
        ["sh", "-c", entry["hooks"][0]["command"]],
        input=payload, text=True, capture_output=True, cwd=wt,
    )  # fmt: skip
    assert proc.returncode == 2 and not marker.exists()


@pytest.mark.parametrize(
    ("step", "status"),
    [
        (
            {"init": {"apiKeySource": "ANTHROPIC_API_KEY"}, "stall_after": "system"},
            SessionStatus.AUTH_BLOCKED,
        ),
        (
            {"rate_limit": {"status": "allowed", "isUsingOverage": True},
             "stall_after": "rate_limit_event"},
            SessionStatus.USAGE_LIMIT,
        ),
    ],
)  # fmt: skip
def test_m2_a_bad_init_or_overage_stops_the_session_at_once(
    fake: Fake, tmp_path: Path, step: dict[str, Any], status: SessionStatus
) -> None:
    fake.plan({"session": [{"output": PLANNER_OUT, **step}]})
    a = Assignment("planner", "PLAN", "t", "t", tmp_path / "wt", 120, {})
    (tmp_path / "wt").mkdir()
    start = time.monotonic()
    res = _rt(fake, tmp_path).run(a)
    assert res.status is status and time.monotonic() - start < 20


def test_m3_runtime_does_not_retry_a_failed_resume_itself(fake: Fake, tmp_path: Path) -> None:
    fake.plan({"session": [{"no_result": True, "exit": 1}]})
    res = _rt(fake, tmp_path).run(_a(tmp_path, "developer", "FIX", resume_session_id="gone"))
    assert res.status is SessionStatus.ERROR and len(fake.calls()) == 1


class _FailResumeOnce:
    """Wraps the mock: the first resumed FIX session fails like a rejected resume."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.name, self.seen, self.failed = inner, inner.name, [], False

    def run(self, a: Assignment) -> SessionResult:
        self.seen.append(a)
        if a.inputs.get("resume_session_id") and not self.failed:
            self.failed = True
            return SessionResult(SessionStatus.ERROR, None, detail="no such session")
        return self.inner.run(a)  # type: ignore[no-any-return]


def test_m3_orchestrator_retry_drops_the_resume_and_counts_both(
    env_factory: Callable[..., Any],
) -> None:
    env = env_factory(script(developer__GREEN=[dev("GREEN")]))
    env.store.add_task("Needs a fix", "")
    env.orch.runtime = rec = _FailResumeOnce(env.runtime)
    env.go()
    fixes = [a for a in rec.seen if a.phase == "FIX"]
    assert [bool(a.inputs.get("resume_session_id")) for a in fixes][:2] == [True, False]
    rows = env.q(
        "select s.status from agent_sessions s join task_attempts a on a.id=s.attempt_id"
        " where a.phase='FIX' order by s.started_at, s.rowid"
    )
    assert [r[0] for r in rows][:2] == ["ERROR", "OK"]


def test_m4_hook_allows_structured_output(tmp_path: Path) -> None:
    assert decide("StructuredOutput", {"summary": "x"}, tmp_path, set()).allowed


@pytest.mark.parametrize(
    "path",
    ["CLAUDE.md", "api/CLAUDE.md", "CLAUDE.local.md", "src/x/CLAUDE.local.md", "AGENTS.md",
     "api/AGENTS.md", "api/.claude/settings.json", "Claude.md"],
)  # fmt: skip
def test_m5_memory_files_need_approval(tmp_path: Path, path: str) -> None:
    d = decide("Write", {"file_path": str(tmp_path / path), "content": "x"}, tmp_path, set())
    assert not d.allowed


def test_m6_hook_has_an_explicit_timeout(fake: Fake, tmp_path: Path) -> None:
    a = _a(tmp_path, "developer", "RED")
    [entry] = _rt(fake, tmp_path).settings(a, tmp_path)["hooks"]["PreToolUse"]
    assert isinstance(entry["hooks"][0].get("timeout"), int)


def test_l7_children_left_after_a_normal_exit_are_killed(fake: Fake, tmp_path: Path) -> None:
    pid_file = tmp_path / "orphan.pid"
    fake.plan({"session": [{"output": PLANNER_OUT, "orphan_pid_file": str(pid_file)}]})
    assert _rt(fake, tmp_path).run(_a(tmp_path)).status is SessionStatus.OK
    pid = int(pid_file.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail(f"process {pid} survived the session")


def test_l8_transcript_keeps_the_hook_config(fake: Fake, tmp_path: Path) -> None:
    fake.plan({"session": [{"output": PLANNER_OUT}]})
    res = _rt(fake, tmp_path).run(_a(tmp_path, "developer", "RED"))
    first = json.loads(res.transcript.splitlines()[0])
    assert first["type"] == "devagent_settings" and "PreToolUse" in first["settings"]["hooks"]
    assert first["argv"][0] == str(fake.bin)


def test_l9_refused_claude_start_touches_no_state(cli: Callable[..., Cli]) -> None:
    c = cli()
    out = c("start", "--runtime", "claude", "--claude-bin", "/nonexistent/claude")
    assert out.returncode == 2 and not c.db_path.exists()


@pytest.fixture
def fake(tmp_path: Path) -> Fake:
    return Fake(tmp_path)


assert sys.version_info >= (3, 11)  # `-P` needs 3.11


def test_m5_memory_files_block_the_commit_and_the_plan() -> None:
    from devagent.policy import ChangedFile, classify, diff_gate

    assert diff_gate([ChangedFile("api/CLAUDE.md", "M", ("x",))], set())
    tier, reasons = classify({"files_to_change": ["AGENTS.md"]})
    assert tier != "DO_FREELY" and any("AGENTS.md" in r for r in reasons)
