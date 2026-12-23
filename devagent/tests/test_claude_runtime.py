"""ClaudeCodeRuntime (A2_PLAN T1) against a fake `claude`: no test spends usage."""

import json
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from devagent.roles import SCHEMAS, prompt_path
from devagent.runtime.base import Assignment, SessionStatus
from devagent.runtime.claude import ClaudeCodeRuntime

FAKE = Path(__file__).parent / "fixtures" / "fake_claude.py"
NOW = 1_800_000_000.0  # 2027-01-15, before the fake's 2099 expiry
PLANNER_OUT = {
    "summary": "s",
    "files_to_change": [],
    "tests_to_add": [],
    "change_class": "docs",
    "actions_needing_approval": [],
    "risks": [],
}


class Fake:
    def __init__(self, tmp: Path) -> None:
        self.plan_path = tmp / "plan.json"
        self.bin = tmp / "claude"
        self.bin.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "{self.plan_path}" "$@"\n'
        )
        self.bin.chmod(0o755)
        self.plan({})

    def plan(self, plan: dict[str, Any]) -> None:
        self.plan_path.write_text(json.dumps(plan))

    def calls(self, kind: str = "session") -> list[dict[str, Any]]:
        log = self.plan_path.with_suffix(".calls.jsonl")
        rows = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
        return [r for r in rows if r["kind"] == kind]


@pytest.fixture
def fake(tmp_path: Path) -> Fake:
    return Fake(tmp_path)


def _rt(fake: Fake, tmp_path: Path) -> ClaudeCodeRuntime:
    return ClaudeCodeRuntime(tmp_path / "state.db", claude=str(fake.bin), now=lambda: NOW)


def _a(tmp_path: Path, role: str = "planner", phase: str = "PLAN", **inputs: Any) -> Assignment:
    wt = tmp_path / "wt"
    wt.mkdir(exist_ok=True)
    return Assignment(role, phase, "task-1", "Fix the thing", wt, 30, {"body": "b", **inputs})


def _arg(argv: list[str], flag: str) -> str:
    return argv[argv.index(flag) + 1]


def test_ok_session_returns_the_structured_output(fake: Fake, tmp_path: Path) -> None:
    fake.plan({"session": [{"output": PLANNER_OUT}]})
    res = _rt(fake, tmp_path).run(_a(tmp_path))
    assert res.status is SessionStatus.OK and res.output == PLANNER_OUT
    [call] = fake.calls()
    assert res.external_session_id == _arg(call["argv"], "--session-id")
    assert res.usage["output_tokens"] == 5 and '"type": "result"' in res.transcript


def test_argv_is_bounded_and_never_bare(fake: Fake, tmp_path: Path) -> None:
    fake.plan({"session": [{"output": PLANNER_OUT}]})
    _rt(fake, tmp_path).run(_a(tmp_path))
    [call] = fake.calls()
    argv = call["argv"]
    for flag in ("-p", "--verbose", "--restricted", "--strict-mcp-config"):
        assert flag in argv
    assert "--bare" not in argv and "--safe-mode" not in argv
    assert _arg(argv, "--output-format") == "stream-json"
    assert _arg(argv, "--permission-mode") == "dontAsk"
    assert _arg(argv, "--permission-prompts") == "none"
    assert json.loads(_arg(argv, "--json-schema")) == SCHEMAS["planner"]
    assert _arg(argv, "--append-system-prompt-file") == str(prompt_path("planner"))
    assert call["cwd"] == str((tmp_path / "wt").resolve())
    assert "Fix the thing" in call["stdin"]


@pytest.mark.parametrize(
    ("role", "tools"),
    [
        ("planner", ""),  # D16: the Planner reads files from its inputs
        ("developer", "Read,Grep,Glob,Edit,Write,Bash"),
        ("reviewer", "Read,Grep,Glob,Bash"),
    ],
)
def test_role_tools(fake: Fake, tmp_path: Path, role: str, tools: str) -> None:
    _rt(fake, tmp_path).run(_a(tmp_path, role=role, phase="RED"))
    [call] = fake.calls()
    assert _arg(call["argv"], "--tools") == tools
    argv = call["argv"]
    allowed = _arg(argv, "--allowedTools").split(",") if "--allowedTools" in argv else []
    assert bool(allowed) == bool(tools)
    bash = [t for t in allowed if t.startswith("Bash")]
    assert all(t[len("Bash(") :].rstrip(")").split(" ")[0] in ("git", "ls") for t in bash)
    assert bool(bash) == ("Bash" in tools)
    assert not any("pytest" in t or "pnpm" in t or "uv" in t for t in allowed)


def test_settings_file_carries_the_fail_closed_hook(fake: Fake, tmp_path: Path) -> None:
    rt = _rt(fake, tmp_path)
    rt.run(_a(tmp_path, role="developer", phase="RED"))
    [call] = fake.calls()
    [entry] = call["settings"]["hooks"]["PreToolUse"]
    [hook] = entry["hooks"]
    cmd = hook["command"]
    assert entry["matcher"] == "*" and hook["type"] == "command"
    assert "hook pretooluse" in cmd and "--task task-1" in cmd
    assert str(tmp_path / "state.db") in cmd and str((tmp_path / "wt").resolve()) in cmd
    assert cmd.endswith("|| exit 2")  # a hook that crashes denies, it never allows
    assert not Path(_arg(call["argv"], "--settings")).exists()  # removed after the session


def test_child_env_is_an_allowlist(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK",
        "AWS_PROFILE",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "SOME_OTHER_VAR",
    ):
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("LC_ALL", "C")
    rt = _rt(fake, tmp_path)
    rt.run(_a(tmp_path))
    for call in [*fake.calls("auth"), *fake.calls()]:
        env = call["env"]
        assert "PATH" in env and env.get("LC_ALL") == "C"
        bad = [
            k
            for k in env
            if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_", "AWS_", "GOOGLE_"))
            or k == "SOME_OTHER_VAR"
        ]
        assert bad == []


@pytest.mark.parametrize(
    "auth",
    [
        {"set": {"loggedIn": False}},
        {"set": {"authMethod": "console"}},
        {"set": {"apiProvider": "bedrock"}},
        {
            "set": {"loginExpiresAt": "2027-01-15T09:00:00.000Z"}
        },  # after the deadline, in the margin
        {"set": {"loginExpiresAt": None}},
        {"raw": "not json"},
        {"raw": '{"loggedIn": true}'},
        {"exit": 1},
    ],
)
def test_unusable_login_blocks_without_starting_a_session(
    fake: Fake, tmp_path: Path, auth: dict[str, Any]
) -> None:
    fake.plan({"auth": [auth], "session": [{"output": PLANNER_OUT}]})
    res = _rt(fake, tmp_path).run(_a(tmp_path))
    assert res.status is SessionStatus.AUTH_BLOCKED and fake.calls() == []
    assert "example.invalid" not in repr(res)


def test_login_that_changes_during_the_session_blocks(fake: Fake, tmp_path: Path) -> None:
    fake.plan(
        {"auth": [{}, {"set": {"authMethod": "console"}}], "session": [{"output": PLANNER_OUT}]}
    )
    res = _rt(fake, tmp_path).run(_a(tmp_path))
    assert res.status is SessionStatus.AUTH_BLOCKED and "during" in res.detail


@pytest.mark.parametrize(
    ("step", "status"),
    [
        ({"no_result": True}, SessionStatus.ERROR),
        ({"no_result": True, "exit": 1}, SessionStatus.ERROR),
        ({"output": PLANNER_OUT, "result": {"is_error": True}}, SessionStatus.ERROR),
        ({"output": PLANNER_OUT, "result": {"subtype": "error_max_turns"}}, SessionStatus.ERROR),
        ({"output": None}, SessionStatus.INVALID_OUTPUT),
        ({"output": ["not", "an", "object"]}, SessionStatus.INVALID_OUTPUT),
        ({"events": ["garbage line", "{}"]}, SessionStatus.ERROR),
        ({"output": PLANNER_OUT, "result": {"api_error_status": 401}}, SessionStatus.AUTH_BLOCKED),
    ],
)
def test_classification(
    fake: Fake, tmp_path: Path, step: dict[str, Any], status: SessionStatus
) -> None:
    fake.plan({"session": [step]})
    assert _rt(fake, tmp_path).run(_a(tmp_path)).status is status


@pytest.mark.parametrize(
    "info",
    [
        {"status": "rejected", "resetsAt": 1798054800, "rateLimitType": "five_hour"},
        {"status": "allowed_warning_unknown", "resetsAt": 1798054800},
        {"status": "allowed", "isUsingOverage": True},
    ],
)
def test_usage_limit_or_overage_is_usage_limit(
    fake: Fake, tmp_path: Path, info: dict[str, Any]
) -> None:
    fake.plan({"session": [{"output": PLANNER_OUT, "rate_limit": info}]})
    res = _rt(fake, tmp_path).run(_a(tmp_path))
    assert res.status is SessionStatus.USAGE_LIMIT


def test_allowed_rate_limit_event_is_ok(fake: Fake, tmp_path: Path) -> None:
    info = {"status": "allowed", "isUsingOverage": False, "overageStatus": "rejected"}
    fake.plan({"session": [{"output": PLANNER_OUT, "rate_limit": info}]})
    assert _rt(fake, tmp_path).run(_a(tmp_path)).status is SessionStatus.OK


@pytest.mark.parametrize(
    "init",
    [
        {"tools": ["Read", "Grep", "Glob", "Bash", "StructuredOutput"]},
        {"mcp_servers": [{"name": "x", "status": "connected"}]},
        {"plugins": [{"name": "mine", "path": "/Users/x/plugins/mine"}]},
        {"apiKeySource": "ANTHROPIC_API_KEY"},
    ],
)
def test_session_with_an_unexpected_environment_is_blocked(
    fake: Fake, tmp_path: Path, init: dict[str, Any]
) -> None:
    fake.plan({"session": [{"output": PLANNER_OUT, "init": init}]})
    res = _rt(fake, tmp_path).run(_a(tmp_path))
    assert res.status is SessionStatus.AUTH_BLOCKED and res.output is None


def test_timeout_kills_a_process_that_ignores_sigterm(fake: Fake, tmp_path: Path) -> None:
    fake.plan({"session": [{"no_result": True, "sleep_s": 60, "ignore_term": True}]})
    a = Assignment("planner", "PLAN", "task-1", "t", tmp_path, 1, {})
    start = time.monotonic()
    res = _rt(fake, tmp_path).run(a)
    assert res.status is SessionStatus.TIMEOUT and time.monotonic() - start < 15


def test_fix_resumes_the_developer_session(fake: Fake, tmp_path: Path) -> None:
    out = {"phase": "FIX", "files_changed": [], "tests_touched": [], "notes": "n"}
    fake.plan({"session": [{"output": out}]})
    _rt(fake, tmp_path).run(_a(tmp_path, "developer", "FIX", resume_session_id="dev-1"))
    [call] = fake.calls()
    assert _arg(call["argv"], "--resume") == "dev-1" and "--session-id" not in call["argv"]


def test_rejected_resume_starts_one_fresh_session(fake: Fake, tmp_path: Path) -> None:
    out = {"phase": "FIX", "files_changed": [], "tests_touched": [], "notes": "n"}
    fake.plan({"session": [{"no_result": True, "exit": 1}, {"output": out}]})
    res = _rt(fake, tmp_path).run(_a(tmp_path, "developer", "FIX", resume_session_id="gone"))
    first, second = fake.calls()
    assert "--resume" in first["argv"] and "--session-id" in second["argv"]
    assert res.status is SessionStatus.OK


def _hook_command(tmp_path: Path, rt: ClaudeCodeRuntime, task_id: str) -> str:
    wt = tmp_path / "wt"
    wt.mkdir(exist_ok=True)
    a = Assignment("developer", "RED", task_id, "t", wt, 30, {})
    [entry] = rt.settings(a, wt.resolve())["hooks"]["PreToolUse"]
    return str(entry["hooks"][0]["command"])


@pytest.mark.parametrize(("command", "code"), [("git status", 0), ("pytest -q", 2)])
def test_the_settings_hook_really_runs_the_policy(
    fake: Fake, tmp_path: Path, command: str, code: int
) -> None:
    import subprocess

    from devagent.store import Store

    store = Store.open(tmp_path / "state.db")
    tid = store.add_task("t", "")
    cmd = _hook_command(tmp_path, _rt(fake, tmp_path), tid)
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    proc = subprocess.run(["sh", "-c", cmd], input=payload, text=True, capture_output=True)
    assert proc.returncode == code
    kinds = [
        r[0] for r in store.db.execute("select kind from audit_events where kind like 'policy_%'")
    ]
    assert kinds == ["policy_allow" if code == 0 else "policy_deny"]


def test_a_hook_that_cannot_start_denies(fake: Fake, tmp_path: Path) -> None:
    import subprocess

    cmd = _hook_command(tmp_path, _rt(fake, tmp_path), "t").replace(
        sys.executable, "/nonexistent/python"
    )
    payload = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "x"}})
    assert (
        subprocess.run(["sh", "-c", cmd], input=payload, text=True, capture_output=True).returncode
        == 2
    )
