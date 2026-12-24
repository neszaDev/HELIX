"""N1 (discovery 2026-12-24): a gate the task's class requires can never be satisfied by
SKIPPED, and the class comes from the actual diff, not only from the Planner's claim."""

from __future__ import annotations

from pathlib import Path

import pytest

from devagent.config import Gate
from devagent.policy import diff_class
from devagent.verify import met, run_gates
from tests.harness import HostExecutor, dev, script


def _g(name: str, *cmd: str, **kw: object) -> Gate:
    return Gate(name=name, command=tuple(cmd), **kw)  # type: ignore[arg-type]


def _run(tmp_path: Path, gates: list[Gate], change_class: str, tests: tuple[str, ...] = ()):  # type: ignore[no-untyped-def]
    return run_gates(
        tmp_path, gates, change_class, "PASS", tmp_path / "logs", tests, executor=HostExecutor()
    )


WEB = frozenset({"web"})


def test_an_unsupported_gate_the_class_requires_blocks_completion(tmp_path: Path) -> None:
    rs = _run(
        tmp_path,
        [
            _g("lint", "true", classes=WEB),
            _g("web-build", "true", classes=WEB, unsupported="no network"),
        ],
        "web",
    )
    assert [r.result for r in rs] == ["PASS", "SKIPPED"]
    ok, why = met(rs, "PASS")
    assert not ok
    assert "UNVERIFIED" in why and "web-build" in why and "no network" in why


def test_a_gate_for_another_class_is_not_required(tmp_path: Path) -> None:
    rs = _run(
        tmp_path,
        [_g("api", "true", classes=frozenset({"api"})), _g("web", "true", classes=WEB)],
        "api",
    )
    assert [r.result for r in rs] == ["PASS", "SKIPPED"]
    assert met(rs, "PASS") == (True, "")


def test_a_red_gate_with_no_matching_planned_test_is_not_required(tmp_path: Path) -> None:
    rs = _run(
        tmp_path,
        [
            _g("web-new", "true", "{tests}", match="src/**"),
            _g("api-new", "true", "{tests}", match="api/**"),
        ],
        "mixed",
        tests=("api/tests/test_x.py",),
    )
    assert [r.result for r in rs] == ["SKIPPED", "PASS"]
    assert met(rs, "PASS") == (True, "")


def test_unsupported_gates_are_required_under_mixed(tmp_path: Path) -> None:
    rs = _run(
        tmp_path,
        [
            _g("suite", "true"),
            _g("smoke", "true", classes=frozenset({"infra"}), unsupported="socket"),
        ],
        "mixed",
    )
    ok, why = met(rs, "PASS")
    assert not ok and "smoke" in why


@pytest.mark.parametrize(
    ("planned", "paths", "expected"),
    [
        ("api", ["api/app/x.py", "api/tests/test_x.py"], "api"),
        ("api", ["src/app/page.tsx"], "api+web"),  # the plan said api; the diff is web too
        ("docs", ["src/components/a.tsx"], "web"),  # a docs claim cannot hide a web change
        ("docs", ["docs/PRD.md", "wiki/x.md", "README.md"], "docs"),
        ("web", ["tests/e2e/a.spec.ts", "playwright.config.ts"], "web"),
        ("api", ["api/app/x.py", "docs/PROGRESS.md"], "api"),  # docs ride along
        ("api", ["docker/compose.e2e.yml"], "mixed"),  # anything unrecognised needs every gate
        ("api", ["scripts/smoke_compose.sh"], "mixed"),
        ("web", [], "web"),
        ("mixed", ["api/app/x.py"], "api"),  # the diff, not the claim, sets the gates
        ("mixed", [], "mixed"),
        ("web", ["api/app/x.py", "src/a.tsx", "docs/x.md"], "api+web"),
    ],
)
def test_diff_class(planned: str, paths: list[str], expected: str) -> None:
    assert diff_class(planned, paths) == expected


def _api_script(*green_extra: str):  # type: ignore[no-untyped-def]
    t = "api/tests/t_{key}.sh"
    green = {"api/impl_{key}.txt": "x\n", **{p: "x\n" for p in green_extra}}
    s = script(
        developer__RED=[dev("RED", {t: "test -f api/impl_{key}.txt\n"})],
        developer__GREEN=[dev("GREEN", green)],
    )
    plan = s["default"]["planner"][0]["output"]
    plan.update(change_class="api", files_to_change=[t], tests_to_add=[{"path": t, "name": "t"}])
    return s


def test_a_planned_api_class_does_not_skip_web_gates_for_a_web_diff(env_factory) -> None:  # type: ignore[no-untyped-def]
    """Orchestrator level: the plan claims `api`, the Developer edits src/; the web gate runs and,
    being unsupported here, blocks the task instead of letting it commit."""
    env = env_factory(_api_script("src/app_{key}.ts"))
    env.config = env.config.__class__(
        **{
            **env.config.__dict__,
            "gates": (
                *env.config.gates,
                _g("web-build", "true", classes=WEB, unsupported="no network in the sandbox"),
            ),
        }
    )
    env.orch.config = env.config
    env.store.add_task("Web change", "b", "manual", None, 100, "k-web")
    assert env.go().value == "BLOCKED"
    assert "web-build" in env.run_row()["halt_reason"]
    assert env.agent_commits() == []


def test_the_report_says_why_each_gate_did_not_pass(env_factory) -> None:  # type: ignore[no-untyped-def]
    env = env_factory(_api_script())
    env.config = env.config.__class__(
        **{
            **env.config.__dict__,
            "gates": (*env.config.gates, _g("other", "true", classes=frozenset({"infra-x"}))),
        }
    )
    env.orch.config = env.config
    env.store.add_task("Task", "b", "manual", None, 100, "k-report")
    assert env.go().value == "COMPLETED"
    (path,) = [r[0] for r in env.q("select path from artifacts where kind='report'")]
    text = Path(path).read_text()
    assert "- new-tests: PASS (expect PASS)" in text
    assert "- other: SKIPPED (expect PASS): not required for change class" in text
