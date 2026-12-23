"""Deterministic gate runner (AD-07). SKIPPED and UNVERIFIED never count as PASS."""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from devagent.config import Gate
from devagent.policy import child_env, match_any
from devagent.redact import redact

TAIL_CHARS = 2048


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


def _expand(gate: Gate, tests: Sequence[str], cwd: Path) -> list[str] | None:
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
            argv.append(part.replace("{worktree}", str(cwd)))
    return argv


def _skip(
    gate: Gate, expect: str, reason: str, result: str = "SKIPPED", command: str = ""
) -> GateResult:
    return GateResult(
        gate.name, command or shlex.join(gate.command), expect, result, reason, None, 0, None, ""
    )


def _run_one(argv: list[str], cwd: Path, timeout_s: int, log: Path) -> tuple[int | None, str]:
    with log.open("wb") as out:
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=child_env(),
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
) -> list[GateResult]:
    log_dir.mkdir(parents=True, exist_ok=True)
    results: list[GateResult] = []
    for gate in gates:
        if change_class != "mixed" and not ({"any", change_class} & gate.classes):
            results.append(_skip(gate, expect, f"not required for change class {change_class}"))
            continue
        argv = _expand(gate, tests, cwd)
        if argv is None:
            results.append(_skip(gate, expect, "no planned test matches this gate"))
            continue
        command = shlex.join(argv)
        run_dir = cwd / gate.cwd
        if not run_dir.is_dir():
            results.append(
                _skip(gate, expect, f"gate directory {gate.cwd} missing", "UNVERIFIED", command)
            )
            continue
        if (
            shutil.which(argv[0], path=child_env().get("PATH")) is None
            and not (run_dir / argv[0]).is_file()
        ):
            results.append(_skip(gate, expect, f"{argv[0]} not found", "UNVERIFIED", command))
            continue
        log = log_dir / f"{len(list(log_dir.iterdir())):03d}-{gate.name}.log"
        if gate.precheck:
            code, why = (
                (None, "precheck executable missing")
                if shutil.which(gate.precheck[0]) is None
                else _run_one(list(gate.precheck), run_dir, 30, log)
            )
            if code != 0:
                results.append(
                    _skip(gate, expect, f"precheck failed: {why or code}", "UNVERIFIED", command)
                )
                continue
        start = time.monotonic()
        code, why = _run_one(argv, run_dir, gate.timeout_s, log)
        ms = int((time.monotonic() - start) * 1000)
        text = redact(log.read_text(errors="replace"))
        log.write_text(text)
        results.append(
            GateResult(
                gate.name,
                command,
                expect,
                "PASS" if code == 0 else "FAIL",
                why or ("" if code == 0 else f"exit {code}"),
                code,
                ms,
                str(log),
                text[-TAIL_CHARS:],
            )
        )
    return results


def met(results: Sequence[GateResult], expect: str) -> tuple[bool, str]:
    ran = [r for r in results if r.result != "SKIPPED"]
    unverified = [r.gate for r in ran if r.result == "UNVERIFIED"]
    if unverified:
        return False, f"UNVERIFIED: {', '.join(unverified)}"
    if not ran:
        return False, "no required gate ran"
    wrong = [r.gate for r in ran if r.result != expect]
    if wrong:
        return False, f"expected {expect} from {', '.join(wrong)}"
    return True, ""
