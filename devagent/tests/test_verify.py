import os
import time
from pathlib import Path

import pytest

from devagent.config import Gate
from devagent.verify import met, run_gates
from tests.harness import HostExecutor


def _g(name: str, *cmd: str, **kw: object) -> Gate:
    return Gate(name=name, command=tuple(cmd), **kw)  # type: ignore[arg-type]


def _run(
    tmp_path: Path,
    gates: list[Gate],
    expect: str = "PASS",
    change_class: str = "api",
    tests: tuple[str, ...] = (),
):  # type: ignore[no-untyped-def]
    return run_gates(
        tmp_path, gates, change_class, expect, tmp_path / "logs", tests, executor=HostExecutor()
    )


def test_exit_0_is_pass(tmp_path: Path) -> None:
    [r] = _run(tmp_path, [_g("ok", "true")])
    assert r.result == "PASS" and r.exit_code == 0 and r.expect == "PASS"
    assert met([r], "PASS") == (True, "")


def test_nonzero_is_fail(tmp_path: Path) -> None:
    [r] = _run(tmp_path, [_g("bad", "false")])
    assert r.result == "FAIL" and not met([r], "PASS")[0]


def test_expect_fail_records_raw_outcome(tmp_path: Path) -> None:
    [r] = _run(tmp_path, [_g("red", "false")], expect="FAIL")
    assert r.result == "FAIL" and r.expect == "FAIL"
    assert met([r], "FAIL")[0]
    [ok] = _run(tmp_path, [_g("red", "true")], expect="FAIL")
    assert not met([ok], "FAIL")[0]


def test_missing_binary_is_unverified(tmp_path: Path) -> None:
    [r] = _run(tmp_path, [_g("x", "definitely-not-a-binary-xyz")])
    assert r.result == "UNVERIFIED"
    ok, reason = met([r], "PASS")
    assert not ok and "UNVERIFIED" in reason


def test_failed_precheck_is_unverified(tmp_path: Path) -> None:
    [r] = _run(tmp_path, [_g("db", "true", precheck=("false",))])
    assert r.result == "UNVERIFIED" and "precheck" in r.reason


def test_timeout_is_fail_and_kills_children(tmp_path: Path) -> None:
    gate = _g("slow", "sh", "-c", "sleep 30 & echo $! > child.pid; wait", timeout_s=1)
    start = time.monotonic()
    [r] = _run(tmp_path, [gate])
    assert r.result == "FAIL" and "timeout" in r.reason and time.monotonic() - start < 10
    pid = int((tmp_path / "child.pid").read_text())
    for _ in range(40):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    pytest.fail("child process survived the timeout")


def test_skipped_never_counts_as_pass(tmp_path: Path) -> None:
    rs = _run(tmp_path, [_g("web", "true", classes=frozenset({"web"}))], change_class="api")
    assert [r.result for r in rs] == ["SKIPPED"]
    ok, reason = met(rs, "PASS")
    assert not ok and "no required gate ran" in reason


def test_mixed_class_runs_every_gate(tmp_path: Path) -> None:
    rs = _run(
        tmp_path,
        [
            _g("web", "true", classes=frozenset({"web"})),
            _g("api", "true", classes=frozenset({"api"})),
        ],
        change_class="mixed",
    )
    assert [r.result for r in rs] == ["PASS", "PASS"]


def test_tests_token_expands_filtered_and_relative_to_cwd(tmp_path: Path) -> None:
    (tmp_path / "api" / "tests").mkdir(parents=True)
    (tmp_path / "api" / "tests" / "t.sh").write_text("exit 0\n")
    gate = _g("api-new", "sh", "{tests}", cwd="api", match="api/tests/**")
    [r] = _run(tmp_path, [gate], tests=("api/tests/t.sh", "src/x.test.tsx"))
    assert r.result == "PASS" and r.command == "sh tests/t.sh"
    [s] = _run(tmp_path, [gate], tests=("src/x.test.tsx",))
    assert s.result == "SKIPPED"


def test_log_written_redacted_and_tail_bounded(tmp_path: Path) -> None:
    gate = _g("noisy", "sh", "-c", "yes x | head -5000; echo GROQ_API_KEY=abc123")
    [r] = _run(tmp_path, [gate])
    assert r.log_path is not None
    log = Path(r.log_path).read_text()
    assert "abc123" not in log and "GROQ_API_KEY=[REDACTED]" in log
    assert len(r.tail) <= 2048 and "abc123" not in r.tail


def test_gate_does_not_receive_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-pass")
    [r] = _run(tmp_path, [_g("env", "sh", "-c", 'test -z "$ANTHROPIC_API_KEY"')])
    assert r.result == "PASS"
