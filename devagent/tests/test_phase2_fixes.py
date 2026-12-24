"""Deferred minors fixed in Phase 2 (2026-12-24 triage), each seen failing first."""

import copy
import subprocess
from pathlib import Path

import pytest

from devagent.states import State
from tests.harness import BASE, dev, script


# A0 M5: a RED session that writes no test made the gate fail ("file not found"), which
# counted as "the new test fails first" without any test.
def test_red_blocks_when_a_planned_test_file_was_not_written(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory(script(developer__RED=[dev("RED")]))
    e.store.add_task("No test written", "")
    assert e.go() is State.BLOCKED
    why = e.run_row()["halt_reason"]
    assert "tests/t_" in why and "not written" in why
    assert e.q("select count(*) from task_attempts where phase='GREEN'")[0][0] == 0


def test_red_blocks_a_planned_test_path_outside_the_worktree(env_factory) -> None:  # type: ignore[no-untyped-def]
    s = copy.deepcopy(BASE)
    plan = s["default"]["planner"][0]["output"]
    plan["tests_to_add"] = [{"path": "../t_out.sh", "name": "t_out"}]
    s["default"]["developer.RED"][0]["edits"] = {"tests/t_{key}.sh": "test -f impl_{key}.txt\n"}
    e = env_factory(s)
    e.store.add_task("Escaping test path", "")
    assert e.go() is State.BLOCKED
    assert "../t_out.sh" in e.run_row()["halt_reason"]
    assert e.q("select count(*) from task_attempts where phase='GREEN'")[0][0] == 0


# A1 #11: an unknown discovery_ref read no documents and reported "no pending tasks" (exit 0).
def _bad_ref(cli):  # type: ignore[no-untyped-def]
    c = cli(tasks_per_run=1)
    c.config.write_text('discovery_ref = "no-such-ref"\n' + c.config.read_text())
    return c


def test_discover_refuses_an_unknown_ref(cli) -> None:  # type: ignore[no-untyped-def]
    out = _bad_ref(cli)("discover", "--dry-run")
    assert out.returncode == 2 and "no-such-ref" in out.stderr


def test_loop_stops_on_an_unknown_discovery_ref(cli) -> None:  # type: ignore[no-untyped-def]
    c = _bad_ref(cli)
    out = c("loop", "--runtime", "mock", "--script", str(c.script), "--max-runs", "1")
    assert out.returncode == 2 and "no-such-ref" in out.stderr
    stops = [r[0] for r in c.q("select detail_json from audit_events where kind='loop_stop'")]
    assert len(stops) == 1 and "no-such-ref" in stops[0]


# A0 M8: a crash after VERIFY recorded its gates, before the transition, reruns VERIFY on the
# same attempt; both rows reached REVIEW, report.md and the committed PROGRESS line.
def test_gates_for_lists_each_gate_once_with_the_latest_result(env_factory) -> None:  # type: ignore[no-untyped-def]
    e = env_factory()
    e.store.add_task("Task one", "")
    assert e.go() is State.COMPLETED
    green = e.q("select id from task_attempts where phase='GREEN'")[0][0]
    first = [g["gate"] for g in e.store.gates_for(green)]
    e.store.record_gate(green, first[0], "cmd", "PASS", "FAIL", "rerun", 1, 5, None)
    rows = e.store.gates_for(green)
    assert [g["gate"] for g in rows] == first
    assert rows[0]["result"] == "FAIL" and rows[0]["reason"] == "rerun"


# Review R-M2: an empty or uncollectable test file fails pytest with exit 5 or 2, which also
# passed as "the new test fails first". Only a real test failure (exit 1) counts.
@pytest.mark.parametrize(("code", "ok"), [(1, True), (2, False), (4, False), (5, False)])
def test_red_counts_only_a_real_test_failure(code: int, ok: bool) -> None:
    from devagent.verify import GateResult, met

    r = GateResult("api-new-tests", "pytest", "FAIL", "FAIL", f"exit {code}", code, 1, None, "")
    good, why = met([r], "FAIL")
    assert good is ok
    if not ok:
        assert "not a test failure" in why and f"exit {code}" in why


# Review R-M3: api+web was "mixed", which requires the unsupported infra gates, so every
# full-stack task blocked. It runs the api and web gates; only unknown paths are "mixed".
def test_an_api_and_web_change_runs_both_gate_sets_but_not_infra(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from tests.test_n1_gates import _g, _run

    gates = [
        _g("api", "true", classes=frozenset({"api"})),
        _g("web", "true", classes=frozenset({"web"})),
        _g("stack", "true", classes=frozenset({"infra"}), unsupported="socket"),
    ]
    rs = _run(tmp_path, gates, "api+web")
    assert [(r.gate, r.result, r.required) for r in rs] == [
        ("api", "PASS", True),
        ("web", "PASS", True),
        ("stack", "SKIPPED", False),
    ]


# Review R-M4: src/app/layout.tsx as a manifest put it in the image tag, so a task that edited
# it never matched any image (the image is built from the base branch). It is a build input
# only: in the build context, not in the tag.
def test_build_files_reach_the_build_context_but_not_the_tag(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from devagent import sandbox

    seen: dict[str, bytes] = {}

    def fake_run(argv, **kw):  # type: ignore[no-untyped-def]
        ctx = Path(argv[-1])
        for p in ctx.rglob("*"):
            if p.is_file():
                seen[p.relative_to(ctx).as_posix()] = p.read_bytes()
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    log = tmp_path / "b.log"
    df, man = b"FROM x\n", [("package.json", b"{}")]
    a = sandbox.build_image(df, man, "img", log, build_files=[("src/app/layout.tsx", b"v1")])
    b = sandbox.build_image(df, man, "img", log, build_files=[("src/app/layout.tsx", b"v2")])
    assert a == b == f"img:{sandbox.image_tag(df, man)}"
    assert seen["src/app/layout.tsx"] == b"v2" and seen["package.json"] == b"{}"


def test_repo_config_keeps_layout_out_of_the_tag_and_prechecks_fonts() -> None:
    from devagent.config import load_config

    repo = Path(__file__).resolve().parents[2]
    cfg = load_config(repo / "devagent" / "config.toml", repo=repo)
    assert cfg.sandbox is not None
    assert "src/app/layout.tsx" not in cfg.sandbox.manifests
    assert cfg.sandbox.build_files == ("src/app/layout.tsx",)
    gates = {g.name: g for g in cfg.gates}
    for n in ("web-build", "e2e"):
        assert "/opt/fonts/capture.cjs --check" in " ".join(gates[n].precheck or ()), n


# Review LOW: a required setup gate that cannot run (unsupported) let the task proceed,
# because only gates that ran were checked. It is UNVERIFIED, so the task stops.
def test_an_unsupported_required_setup_gate_stops_the_task(cli) -> None:  # type: ignore[no-untyped-def]
    c = cli(extra_toml='[[setup]]\nname = "setup"\ncommand = ["true"]\nunsupported = "no socket"\n')
    tid = c.add("Task one")
    out = c.start()
    assert out.returncode == 1, out.stderr
    assert c.q("select status from tasks where id=?", tid)[0][0] == "FAILED"
    assert any("UNVERIFIED" in (r[0] or "") for r in c.q("select detail_json from audit_events"))
