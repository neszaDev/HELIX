"""Claude Code runtime (A2, ARCHITECTURE §9 and AD-04): bounded `claude -p` sessions on the
author's subscription login, never an API key, never `--bare`."""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from devagent.policy import CREDENTIAL_NAME
from devagent.redact import redact
from devagent.roles import SCHEMAS, prompt_path
from devagent.runtime.base import Assignment, SessionResult, SessionStatus

ROLE_TOOLS: dict[str, tuple[str, ...]] = {
    "planner": (),  # D16: no file tools; the base branch's files come in its inputs
    "developer": ("Read", "Grep", "Glob", "Edit", "Write", "Bash"),
    "reviewer": ("Read", "Grep", "Glob", "Bash"),
}
# The permission layer's copy of the hook's Bash allowlist (D15): either one alone denies.
BASH_ALLOWED = tuple(
    p for c in ("git diff", "git status", "git log", "git show", "ls")
    for p in (f"Bash({c})", f"Bash({c} *)")
)  # fmt: skip
ENV_NAMES = frozenset({"PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "TERM", "TMPDIR"})
EXPIRY_MARGIN_S = 24 * 3600  # stay clear of the CLI's expiry prompt, which offers Console billing
AUTH_TIMEOUT_S = 30
SRC = Path(__file__).resolve().parents[2]  # .../devagent/src, for the hook's PYTHONPATH


def claude_env(env: Mapping[str, str] = os.environ) -> dict[str, str]:
    """The child's environment: an allowlist, then the credential filter on top (AD-04)."""
    return {
        k: v
        for k, v in env.items()
        if (k in ENV_NAMES or k.startswith("LC_")) and not CREDENTIAL_NAME.search(k)
    }


def _expiry(value: object) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def check_auth(raw: str, deadline: float) -> str | None:
    """Why `claude auth status` output is not a usable subscription login, or None. Only the
    checked fields are named; the account email is never read into a message."""
    try:
        d = json.loads(raw)
    except json.JSONDecodeError:
        return "auth status is not JSON"
    if not isinstance(d, dict):
        return "auth status is not an object"
    if d.get("loggedIn") is not True:
        return "not logged in"
    if d.get("authMethod") != "claude.ai":
        return f"auth method is {str(d.get('authMethod'))[:40]!r}, not claude.ai"
    if d.get("apiProvider") != "firstParty":
        return f"api provider is {str(d.get('apiProvider'))[:40]!r}, not firstParty"
    expires = _expiry(d.get("loginExpiresAt"))
    if expires is None:
        return "login expiry is missing or unreadable"
    if expires <= deadline + EXPIRY_MARGIN_S:
        return "the login expires within a day of the session deadline: run /login"
    return None


def parse_stream(text: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[Any]]:
    """The `init` event, the last `result` event, and every rate-limit info, from stream-json."""
    init: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    limits: list[Any] = []
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(e, dict):
            continue
        if e.get("type") == "system" and e.get("subtype") == "init":
            init = e
        elif e.get("type") == "result":
            result = e
        elif e.get("type") == "rate_limit_event":
            limits.append(e.get("rate_limit_info"))
    return init, result, limits


def _environment_problem(init: dict[str, Any] | None, role: str) -> str | None:
    """The session must hold only its role's tools, no MCP server, no non-built-in plugin and
    no API key (A2 verification checklist)."""
    if init is None:
        return "no init event"
    allowed = {*ROLE_TOOLS[role], "StructuredOutput"}
    tools = init.get("tools")
    if not isinstance(tools, list) or set(tools) - allowed:
        return f"unexpected tools: {sorted(set(tools or []) - allowed)[:10]}"
    if init.get("mcp_servers"):
        return "MCP servers are loaded"
    plugins = init.get("plugins") or []
    if not isinstance(plugins, list) or any(
        not isinstance(p, dict) or p.get("path") != "builtin" for p in plugins
    ):
        return "a plugin that is not built in is loaded"
    if init.get("apiKeySource") != "none":
        return f"API key source is {str(init.get('apiKeySource'))[:40]!r}, not none"
    return None


def classify(
    timed_out: bool,
    exit_code: int | None,
    init: dict[str, Any] | None,
    result: dict[str, Any] | None,
    limits: list[Any],
    role: str,
) -> tuple[SessionStatus, str]:
    if timed_out:
        return SessionStatus.TIMEOUT, "session timed out; process group killed"
    for info in limits:
        info = info if isinstance(info, dict) else {}
        if info.get("isUsingOverage"):
            return SessionStatus.USAGE_LIMIT, "the session drew on overage (paid usage)"
        if info.get("status") != "allowed":  # unknown values count as a limit, never as allowed
            return SessionStatus.USAGE_LIMIT, (
                f"usage limit {str(info.get('status'))[:40]!r}, "
                f"{str(info.get('rateLimitType'))[:20]}, resets at {info.get('resetsAt')}"
            )
    if result is None:
        return SessionStatus.ERROR, f"stream ended without a result (exit {exit_code})"
    if result.get("api_error_status") in (401, 403):
        return SessionStatus.AUTH_BLOCKED, f"API error {result['api_error_status']}"
    problem = _environment_problem(init, role)
    if problem:
        return SessionStatus.AUTH_BLOCKED, f"session environment check failed: {problem}"
    if result.get("is_error") or result.get("subtype") != "success":
        return SessionStatus.ERROR, f"result {str(result.get('subtype'))[:40]}"
    if not isinstance(result.get("structured_output"), dict):
        return SessionStatus.INVALID_OUTPUT, "no structured output object"
    return SessionStatus.OK, ""


def _prompt(a: Assignment) -> str:
    inputs = {k: v for k, v in a.inputs.items() if k not in ("resume_session_id",)}
    return (
        f"Role: {a.role}. Phase: {a.phase}. Task id: {a.task_id}.\n"
        f"Task title: {a.task_title}\n\n"
        f"Inputs (JSON):\n{json.dumps(inputs, indent=1, sort_keys=True, default=str)}\n\n"
        "Return your result only as the structured output.\n"
    )


class ClaudeCodeRuntime:
    name = "claude"

    def __init__(
        self, db: Path, claude: str = "claude", now: Callable[[], float] = time.time
    ) -> None:
        self.db = db
        self.claude = claude
        self.now = now

    def auth_preflight(self, deadline: float) -> str | None:
        try:
            proc = subprocess.run(
                [self.claude, "auth", "status"],
                capture_output=True,
                text=True,
                env=claude_env(),
                timeout=AUTH_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"claude auth status failed: {type(e).__name__}"
        if proc.returncode != 0:
            return f"claude auth status exited {proc.returncode}"
        return check_auth(proc.stdout, deadline)

    def settings(self, a: Assignment, cwd: Path) -> dict[str, Any]:
        hook = shlex.join(
            [
                "env", f"PYTHONPATH={SRC}", sys.executable, "-m", "devagent", "hook", "pretooluse",
                "--worktree", str(cwd), "--db", str(self.db), "--task", a.task_id,
            ]
        )  # fmt: skip
        command = f"{hook} || exit 2"  # a hook that cannot run denies (exit 2), never allows
        return {
            "hooks": {
                "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": command}]}]
            }
        }

    def build_argv(
        self, a: Assignment, settings: Path, session_id: str, resume_id: str | None
    ) -> list[str]:
        tools = ROLE_TOOLS[a.role]
        allowed = [t for t in tools if t != "Bash"] + (
            list(BASH_ALLOWED) if "Bash" in tools else []
        )
        argv = [
            self.claude, "-p", "--output-format", "stream-json", "--verbose",
            "--restricted", "--strict-mcp-config", "--settings", str(settings),
            "--tools", ",".join(tools), *(["--allowedTools", ",".join(allowed)] if allowed else []),
            "--permission-mode", "dontAsk", "--permission-prompts", "none",
            "--json-schema", json.dumps(SCHEMAS[a.role]),
            "--append-system-prompt-file", str(prompt_path(a.role)),
        ]  # fmt: skip
        return [*argv, "--resume", resume_id] if resume_id else [*argv, "--session-id", session_id]

    def run(self, a: Assignment) -> SessionResult:
        why = self.auth_preflight(self.now() + a.timeout_s)
        if why:
            return SessionResult(SessionStatus.AUTH_BLOCKED, None, detail=why)
        resume = a.inputs.get("resume_session_id")
        res = self._once(a, resume if isinstance(resume, str) and resume else None)
        if resume and res.status is SessionStatus.ERROR:  # the CLI may not know the session
            res = self._once(a, None)
        after = self.auth_preflight(self.now())
        if after:
            return SessionResult(
                SessionStatus.AUTH_BLOCKED,
                None,
                res.external_session_id,
                res.usage,
                res.transcript,
                f"login changed during the session: {after}",
            )
        return res

    def _once(self, a: Assignment, resume_id: str | None) -> SessionResult:
        with tempfile.TemporaryDirectory(prefix="devagent-claude-") as tmp:
            d = Path(tmp)
            cwd = a.worktree.resolve() if a.worktree else (d / "empty")
            cwd.mkdir(exist_ok=True)
            settings = d / "settings.json"
            settings.write_text(json.dumps(self.settings(a, cwd)))
            sid = str(uuid.uuid4())
            stream, errors = d / "stream.jsonl", d / "stderr.txt"
            timed_out, code = False, None
            with stream.open("wb") as out, errors.open("wb") as err:
                proc = subprocess.Popen(
                    self.build_argv(a, settings, sid, resume_id),
                    cwd=cwd,
                    stdin=subprocess.PIPE,
                    stdout=out,
                    stderr=err,
                    env=claude_env(),
                    start_new_session=True,
                )
                try:
                    proc.communicate(_prompt(a).encode(), timeout=a.timeout_s)
                    code = proc.returncode
                except subprocess.TimeoutExpired:
                    timed_out = True
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)  # the group: SIGTERM may be ignored
                    except (ProcessLookupError, PermissionError):
                        proc.kill()
                    proc.communicate()
            text = stream.read_text(errors="replace")
            stderr = errors.read_text(errors="replace").strip()
        init, result, limits = parse_stream(text)
        status, detail = classify(timed_out, code, init, result, limits, a.role)
        if status is SessionStatus.ERROR and stderr:
            detail = f"{detail}: {redact(stderr[-200:])}"
        result = result or {}
        output = result.get("structured_output") if status is SessionStatus.OK else None
        raw_usage = result.get("usage")
        usage: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
        if "total_cost_usd" in result:
            usage = {**usage, "cost_usd": result["total_cost_usd"]}  # as reported, not billed
        external = result.get("session_id")
        return SessionResult(
            status,
            output,
            external if isinstance(external, str) else (resume_id or sid),
            usage,
            text,
            detail,
        )
