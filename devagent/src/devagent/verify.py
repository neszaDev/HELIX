"""Deterministic gate runner (AD-07). SKIPPED and UNVERIFIED never count as PASS.

Gates that run repository code go to an Executor: in production the DockerSandbox (§15). Only
`host` gates (`git diff`, checked by config) run here on the host. There is no host fallback.
"""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from devagent.config import Gate
from devagent.policy import child_env, host_git_env, match_any
from devagent.redact import redact

TAIL_CHARS = 2048
# docker run: 125 the container could not start, 126 not executable, 127 not found
LAUNCH_ERRORS = {125: "the sandbox could not run the gate", 126: "not executable", 127: "not found"}


class Executor(Protocol):
    def workdir(self, worktree: Path) -> str: ...

    def reap(self) -> list[str]: ...

    def preflight(self, worktree: Path) -> str | None: ...

    def run(
        self,
        argv: Sequence[str],
        worktree: Path,
        cwd_rel: str,
        timeout_s: int,
        log: Path,
        services: Sequence[str] = (),
    ) -> tuple[int | None, str]: ...


@dataclass(frozen=True)
class GateResult:
    gate: str
    command: str
    expect: str
    result: str  # PASS | FAIL | SKIPPED | UNVERIFIED: the command's own outcome
    reason: str
    exit_code: int | None
    duration_ms: int
    log_path: str | None
    tail: str
    required: bool = True  # False only when the gate does not apply to this change (N1)


def _expand(gate: Gate, tests: Sequence[str], root: str) -> list[str] | None:
    """Expand {tests} and {worktree}. None means no plan test applies to this gate."""
    chosen = [t for t in tests if gate.match is None or match_any(t, [gate.match])]
    if gate.cwd != ".":
        prefix = gate.cwd.rstrip("/") + "/"
        chosen = [t[len(prefix) :] for t in chosen if t.startswith(prefix)]
    argv: list[str] = []
    for part in gate.command:
        if part == "{tests}":
            if not chosen:
                return None
            argv.extend(chosen)
        else:
            argv.append(part.replace("{worktree}", root))
    return argv


def _skip(
    gate: Gate,
    expect: str,
    reason: str,
    result: str = "SKIPPED",
    command: str = "",
    required: bool = True,
) -> GateResult:
    return GateResult(
        gate.name,
        command or shlex.join(gate.command),
        expect,
        result,
        reason,
        None,
        0,
        None,
        "",
        required,
    )


def _run_one(
    argv: list[str], cwd: Path, timeout_s: int, log: Path, env: dict[str, str] | None = None
) -> tuple[int | None, str]:
    with log.open("wb") as out:
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=child_env() if env is None else env,
            start_new_session=True,
        )
        try:
            return proc.wait(timeout=timeout_s), ""
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)  # the whole group, not only the shell
            proc.wait()
            return None, f"timeout after {timeout_s}s"


def run_gates(
    cwd: Path,
    gates: Sequence[Gate],
    change_class: str,
    expect: str,
    log_dir: Path,
    tests: Sequence[str] = (),
    *,
    executor: Executor,
    host_git: Callable[[], list[str]] | None = None,
) -> list[GateResult]:
    """`host_git` gives the pinned `git` argv for host gates (review S1); without it they are
    UNVERIFIED, so a host gate never discovers a git dir from the worktree."""
    log_dir.mkdir(parents=True, exist_ok=True)
    results: list[GateResult] = []
    refusal: list[str | None] = []  # the executor's preflight, asked once per call
    for gate in gates:
        if change_class != "mixed" and not ({"any", *change_class.split("+")} & gate.classes):
            reason = f"not required for change class {change_class}"
            results.append(_skip(gate, expect, reason, required=False))
            continue
        if gate.unsupported:
            results.append(_skip(gate, expect, gate.unsupported))
            continue
        argv = _expand(gate, tests, str(cwd) if gate.host else executor.workdir(cwd))
        if argv is None:
            reason = "no planned test matches this gate"
            results.append(_skip(gate, expect, reason, required=False))
            continue
        if gate.host:  # config allows only `git diff` here; never an external diff or textconv
            try:
                git = host_git() if host_git else None
            except Exception as e:  # GitError: planted metadata or a foreign gitfile
                results.append(_skip(gate, expect, f"host git refused: {e}", "UNVERIFIED"))
                continue
            if git is None:
                results.append(
                    _skip(gate, expect, "no pinned git dir for this worktree", "UNVERIFIED")
                )
                continue
            argv = [*git, argv[1], "--no-ext-diff", "--no-textconv", *argv[2:]]
        command = shlex.join(argv)
        run_dir = cwd / gate.cwd
        if not run_dir.is_dir():
            results.append(
                _skip(gate, expect, f"gate directory {gate.cwd} missing", "UNVERIFIED", command)
            )
            continue
        log = log_dir / f"{len(list(log_dir.iterdir())):03d}-{gate.name}.log"
        if gate.host:
            if shutil.which(argv[0], path=child_env().get("PATH")) is None:
                results.append(_skip(gate, expect, f"{argv[0]} not found", "UNVERIFIED", command))
                continue
            start = time.monotonic()
            code, why = _run_one(argv, run_dir, gate.timeout_s, log, host_git_env())
        else:
            if not refusal:
                refusal.append(executor.preflight(cwd))
            if refusal[0]:
                results.append(_skip(gate, expect, refusal[0], "UNVERIFIED", command))
                continue
            if gate.precheck:
                code, why = executor.run(gate.precheck, cwd, gate.cwd, 30, log)
                if code != 0:
                    reason = f"precheck failed: {why or f'exit {code}'}"
                    results.append(_skip(gate, expect, reason, "UNVERIFIED", command))
                    continue
            start = time.monotonic()
            code, why = executor.run(argv, cwd, gate.cwd, gate.timeout_s, log, gate.services)
        ms = int((time.monotonic() - start) * 1000)
        text = redact(log.read_text(errors="replace")) if log.exists() else ""
        log.write_text(text)
        launch = LAUNCH_ERRORS.get(code) if code is not None else None
        result = "PASS" if code == 0 else "UNVERIFIED" if launch else "FAIL"
        reason = why or ("" if code == 0 else f"exit {code}" + (f": {launch}" if launch else ""))
        results.append(
            GateResult(
                gate.name, command, expect, result, reason, code, ms, str(log), text[-TAIL_CHARS:]
            )
        )
    return results


def met(results: Sequence[GateResult], expect: str) -> tuple[bool, str]:
    """True only when every gate the change requires produced `expect`. A required gate that
    was not run (unsupported) is UNVERIFIED, never satisfied (N1)."""
    not_run = [
        f"{r.gate} not run ({r.reason})" for r in results if r.required and r.result == "SKIPPED"
    ]
    if not_run:
        return False, f"UNVERIFIED: required gate {'; '.join(not_run)}"
    ran = [r for r in results if r.result != "SKIPPED"]
    unverified = [r.gate for r in ran if r.result == "UNVERIFIED"]
    if unverified:
        return False, f"UNVERIFIED: {', '.join(unverified)}"
    if not ran:
        return False, "no required gate ran"
    wrong = [r.gate for r in ran if r.result != expect]
    if wrong:
        return False, f"expected {expect} from {', '.join(wrong)}"
    # RED: pytest exits 2, 4 or 5 for a collection error, bad usage or no tests
    if expect == "FAIL":
        odd = [f"{r.gate} (exit {r.exit_code})" for r in ran if r.exit_code != 1]
        if odd:
            return False, f"not a test failure: {', '.join(odd)}"
    return True, ""
