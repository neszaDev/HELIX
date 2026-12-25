"""Self-tests for the retrieval mutation harness (evals/mutation), on a tiny fixture project."""

import ast
import dataclasses
import json
import re
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from app.modules.evaluations import benchmark
from evals.mutation import harness
from evals.mutation.mutations import (
    BENCH,
    LINUX,
    MATCHES,
    MUTATIONS,
    RECONCILE,
    EditJson,
    Mutation,
    MutationError,
    RunPy,
    Sub,
    result_rel,
)

CALC = (
    "LIMIT = 10\n\n\ndef over(x):\n    if x < 0:\n        raise ValueError(x)\n"
    "    return x >= LIMIT\n"
)
TESTS = """import pytest

from app.calc import over


def test_limit():
    assert over(10) and not over(9)


def test_raises():
    with pytest.raises(ValueError):
        over(-1)


def test_other():
    assert True


def test_labelled():
    label = "LIMIT-CHECK"  # appears in the source, never in a failure explanation
    assert over(10) and label


def test_tmp(tmp_path):
    assert "helix-mutation-" in str(tmp_path)  # pytest's temp dirs live in the copy's root
"""
LIMIT_TEST = "tests/test_calc.py::test_limit"
GT = Sub("app/calc.py", "x >= LIMIT", "x > LIMIT")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    (src / "app").mkdir(parents=True)
    (src / "tests").mkdir()
    (src / "app" / "__init__.py").write_text("")
    (src / "app" / "calc.py").write_text(CALC)
    (src / "tests" / "__init__.py").write_text("")
    (src / "tests" / "test_calc.py").write_text(TESTS)
    return src


def mut(
    mid: str,
    apply: Sub | object,
    tests: tuple[str, ...] = (LIMIT_TEST,),
    expect: str = r"over\(10\)",
    platform: str | None = None,
    files: tuple[str, ...] = ("app/calc.py",),
) -> Mutation:
    return Mutation(mid, mid, "fixture", files, apply, tests, expect, platform)  # type: ignore[arg-type]


def go(src: Path, mutations: list[Mutation], **kw: Any) -> dict[str, Any]:
    report: dict[str, Any] = harness.run(
        src,
        mutations,
        probe="app.calc",
        extra=(),
        facts=None,
        models="unused",
        **kw,
    )
    return report


def rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    return list(report["mutations"])


def test_caught_mutation_edits_only_its_copy(project: Path) -> None:
    before = harness.tree_digest(project)
    r = go(project, [mut("gt", GT)])
    row = rows(r)[0]
    assert row["status"] == "CAUGHT", row
    assert row["files_modified"] == ["app/calc.py"] and row["change"].startswith("app/calc.py")
    assert row["cleanup"] == "removed"
    assert r["baseline"]["status"] == "PASS" and r["baseline"]["imports_from_copy"]
    assert r["source_unchanged"] is True and harness.tree_digest(project) == before
    assert (project / "app" / "calc.py").read_text() == CALC


def test_every_mutation_gets_a_fresh_copy(project: Path) -> None:
    seen: list[tuple[Path, str]] = []

    def spy(api: Path, _run: RunPy) -> str:
        seen.append((api, (api / "app" / "calc.py").read_text()))
        (api / "app" / "calc.py").write_text(CALC.replace(">=", ">"))
        return "spy"

    r = go(project, [mut("a", spy), mut("b", spy)])
    assert [row["status"] for row in rows(r)] == ["CAUGHT", "CAUGHT"]
    assert seen[0][0] != seen[1][0]
    assert seen[0][1] == seen[1][1] == CALC  # the second copy never saw the first edit
    assert not seen[0][0].exists() and not seen[1][0].exists()


def test_a_pytest_raises_regression_counts_as_caught(project: Path) -> None:
    drop = Sub("app/calc.py", "        raise ValueError(x)\n", "        pass\n")
    row = rows(
        go(project, [mut("raise", drop, ("tests/test_calc.py::test_raises",), "DID NOT RAISE")])
    )[0]
    assert row["status"] == "CAUGHT", row


def test_a_surviving_mutation_is_not_caught(project: Path) -> None:
    same = Sub("app/calc.py", "LIMIT = 10\n", "LIMIT = 10  # same value\n")
    assert rows(go(project, [mut("same", same)]))[0]["status"] == "NOT_CAUGHT"


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        (mut("syntax", Sub("app/calc.py", "def over(x):", "def over(x)")), "did not run"),
        (
            mut("dep", Sub("app/calc.py", "return x >= LIMIT", "raise ModuleNotFoundError('x')")),
            "ModuleNotFoundError, not an assertion",
        ),
        (mut("missing", GT, ("tests/test_calc.py::test_nope",)), "target test not found"),
        (mut("elsewhere", GT, files=("app/other.py",)), "edit changed"),
        (mut("absent", Sub("app/calc.py", "no such text", "x")), "mutation not applied"),
    ],
    ids=["collection-failure", "import-error", "missing-target", "wrong-file", "not-applied"],
)
def test_harness_failures_are_errors_never_caught(
    project: Path, mutation: Mutation, reason: str
) -> None:
    row = rows(go(project, [mutation]))[0]
    assert row["status"] == "ERROR" and reason in row["reason"], row


def test_an_unrelated_assertion_is_unverified(project: Path) -> None:
    row = rows(go(project, [mut("other", GT, expect=r"text the failure never shows")]))[0]
    assert row["status"] == "UNVERIFIED", row


def test_a_token_in_the_test_source_does_not_attribute_a_failure(project: Path) -> None:
    """Only the failure explanation counts: printed source lines must not satisfy `expect`."""
    labelled = mut("label", GT, ("tests/test_calc.py::test_labelled",), r"LIMIT-CHECK")
    row = rows(go(project, [labelled]))[0]
    assert row["status"] == "UNVERIFIED", row


def test_an_assertion_raised_in_app_code_is_an_error(project: Path) -> None:
    inner = Sub("app/calc.py", "return x >= LIMIT", "assert x >= 100, 'over(10)'")
    row = rows(go(project, [mut("inner", inner)]))[0]
    assert row["status"] == "ERROR" and "app/calc.py" in row["reason"], row


def test_pytest_temp_dirs_live_in_the_copy(project: Path) -> None:
    same = Sub("app/calc.py", "LIMIT = 10\n", "LIMIT = 10  # same value\n")
    r = go(project, [mut("tmp", same, ("tests/test_calc.py::test_tmp",))])
    assert r["baseline"]["status"] == "PASS" and rows(r)[0]["status"] == "NOT_CAUGHT", r


def test_a_baseline_helper_error_is_reported_not_raised(project: Path) -> None:
    r = harness.run(
        project, [mut("a", GT)], probe="no_such_module", extra=(), facts=None, models="u"
    )
    assert r["baseline"]["status"] == "FAILED"
    assert rows(r)[0]["status"] == "BASELINE_FAILED"


def test_the_report_records_what_was_run(project: Path) -> None:
    r = go(project, [mut("gt", GT)])
    assert re.fullmatch(r"[0-9a-f]{64}", r["source_digest"])
    files = r["harness_files"]
    assert {
        "evals/mutation/harness.py",
        "evals/mutation/mutations.py",
        "tests/test_calc.py",
    } <= set(files)


def test_reports_never_carry_local_temp_paths(project: Path) -> None:
    """A failure that prints its tmp_path must reach the report as <tmp>, resolved or not."""
    shown = Sub("tests/test_calc.py", '"helix-mutation-" in str', '"no-such-dir" in str')
    r = go(
        project,
        [
            mut(
                "path",
                shown,
                ("tests/test_calc.py::test_tmp",),
                "no-such-dir",
                files=("tests/test_calc.py",),
            )
        ],
    )
    assert rows(r)[0]["status"] == "CAUGHT", rows(r)[0]
    text = json.dumps(r)
    base = tempfile.gettempdir()
    assert base not in text and str(Path(base).resolve()) not in text and "<tmp>" in text


def test_edit_errors_never_carry_local_paths(project: Path) -> None:
    def broken(api: Path, run: RunPy) -> str:
        (api / "app" / "calc.py").write_text("def broken(:\n")
        return run("import app.calc")  # the traceback names the copy's path

    r = go(project, [mut("broken", broken)])
    assert rows(r)[0]["status"] == "ERROR", rows(r)[0]
    text = json.dumps(r)
    for local in (
        tempfile.gettempdir(),
        str(Path(tempfile.gettempdir()).resolve()),
        str(Path.home()),
    ):
        assert local not in text, local


def test_edits_refuse_symlinked_targets(tmp_path: Path) -> None:
    real = tmp_path / "real.py"
    real.write_text("a = 1\n")
    (tmp_path / "api" / "evals" / "results").mkdir(parents=True)
    (tmp_path / "api" / "link.py").symlink_to(real)
    with pytest.raises(MutationError, match="symlink"):
        Sub("link.py", "a = 1", "a = 2")(tmp_path / "api", lambda _: "")
    (tmp_path / "api" / result_rel("c400-o60")).symlink_to(real)
    with pytest.raises(MutationError, match="symlink"):
        EditJson("c400-o60", lambda d: None, "x")(tmp_path / "api", lambda _: "")
    assert real.read_text() == "a = 1\n"


def test_copies_never_land_inside_the_source(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inside = project / "tmp"
    inside.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(inside))
    with pytest.raises(RuntimeError, match="inside the source"):
        with harness.isolated_copy(project):
            pass
    assert list(inside.iterdir()) == []


def test_only_the_top_level_model_cache_is_left_out(project: Path) -> None:
    (project / "models").mkdir()
    (project / "models" / "w.bin").write_text("weights")
    (project / "app" / "models").mkdir()
    (project / "app" / "models" / "user.py").write_text("x = 1\n")
    digest = harness.tree_digest(project)
    assert "app/models/user.py" in digest and "models/w.bin" not in digest
    with harness.isolated_copy(project) as copy:
        assert (copy / "app" / "models" / "user.py").exists() and not (copy / "models").exists()


def test_a_timeout_is_an_error(project: Path) -> None:
    slow = Sub("app/calc.py", "return x >= LIMIT", "return __import__('time').sleep(120)")
    row = rows(go(project, [mut("slow", slow)], timeout=15))[0]
    assert row["status"] == "ERROR" and "timed out" in row["reason"], row
    assert row["cleanup"] == "removed"


def test_a_module_that_hangs_on_import_is_an_error_and_still_reported(project: Path) -> None:
    hang = Sub("app/calc.py", "LIMIT = 10", "LIMIT = __import__('time').sleep(120) or 10")
    r = go(project, [mut("hang", hang), mut("gt", GT)], timeout=15)
    assert [row["status"] for row in rows(r)] == ["ERROR", "CAUGHT"], rows(r)
    assert "collection timed out" in rows(r)[0]["reason"] and rows(r)[0]["cleanup"] == "removed"


def test_an_unreadable_junit_file_is_an_error_not_a_crash(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, calls = harness.parse_junit, []

    def truncated(xml: Path, nodes: Any) -> dict[str, dict[str, str]]:
        calls.append(xml)
        if len(calls) > 1:  # the baseline reads its file; the mutation's is cut short
            raise ET.ParseError("no element found: line 1, column 0")
        return real(xml, nodes)

    monkeypatch.setattr(harness, "parse_junit", truncated)
    row = rows(go(project, [mut("gt", GT)]))[0]
    assert row["status"] == "ERROR" and "junit" in row["reason"], row


def test_a_failing_baseline_stops_every_mutation(project: Path) -> None:
    (project / "tests" / "test_calc.py").write_text(TESTS.replace("not over(9)", "over(9)"))
    applied: list[Path] = []

    def spy(api: Path, _run: RunPy) -> str:
        applied.append(api)
        return "spy"

    r = go(project, [mut("a", spy), mut("b", GT)])
    assert r["baseline"]["status"] == "FAILED"
    assert [row["status"] for row in rows(r)] == ["BASELINE_FAILED", "BASELINE_FAILED"]
    assert applied == [] and not harness.ok(r)


def test_platform_restricted_mutations_are_skipped_not_caught(project: Path) -> None:
    applied: list[Path] = []

    def spy(api: Path, run: RunPy) -> str:
        applied.append(api)
        return GT(api, run)

    linux_only = mut("drift", spy, platform=LINUX)
    elsewhere = go(project, [linux_only], here="Darwin-arm64")
    row = rows(elsewhere)[0]
    assert row["status"] == "SKIPPED" and LINUX in row["reason"]
    assert applied == [] and elsewhere["counts"]["CAUGHT"] == 0
    # Where it may run, it runs.
    assert rows(go(project, [linux_only], here=LINUX))[0]["status"] == "CAUGHT"


@pytest.mark.parametrize("raised", [None, RuntimeError, KeyboardInterrupt])
def test_copies_are_removed_after_success_failure_and_interrupt(
    project: Path, raised: type[BaseException] | None
) -> None:
    made: list[Path] = []
    try:
        with harness.isolated_copy(project) as copy:
            made.append(copy.parent)
            assert (copy / "app" / "calc.py").read_text() == CALC
            if raised:
                raise raised
    except BaseException as e:  # the context manager must re-raise what it saw
        assert raised is not None and isinstance(e, raised)
    assert made and not made[0].exists()


def test_secrets_and_caches_are_never_copied_or_hashed(project: Path) -> None:
    (project / ".env").write_text("SECRET=1\n")
    (project / "__pycache__").mkdir()
    with harness.isolated_copy(project) as copy:
        assert not (copy / ".env").exists() and not (copy / "__pycache__").exists()
    assert ".env" not in harness.tree_digest(project)


def test_only_harness_copies_can_be_deleted(tmp_path: Path) -> None:
    for path in (
        tmp_path / f"{harness.PREFIX}x",  # right name, wrong place
        Path(tempfile.mkdtemp(prefix="other-")),  # right place, wrong name
    ):
        path.mkdir(exist_ok=True)
        with pytest.raises(RuntimeError, match="refusing to delete"):
            harness.remove_copy(path)
        assert path.exists()
        path.rmdir()


def test_report_is_json_and_counts_reconcile(project: Path, tmp_path: Path) -> None:
    r = go(
        project,
        [
            mut("gt", GT),
            mut("same", Sub("app/calc.py", "LIMIT = 10\n", "LIMIT = 10 \n")),
            mut("drift", GT, platform=LINUX),
        ],
        here="Darwin-arm64",
    )
    report = json.loads(json.dumps(r))
    statuses = Counter(row["status"] for row in report["mutations"])
    assert report["counts"] == {s: statuses.get(s, 0) for s in harness.STATUSES}
    assert sum(report["counts"].values()) == report["total"] == 3
    assert report["counts"]["CAUGHT"] == 1 and report["counts"]["SKIPPED"] == 1
    assert not harness.ok(report)  # a NOT_CAUGHT mutation is a failed run
    full = report | {
        "run_id": "t",
        "git": {"commit": "c", "branch": "b", "status": "clean"},
        "versions": {},
    }
    (tmp_path / "t.json").write_text(json.dumps(full))
    (tmp_path / "t.md").write_text(harness.markdown(full))
    assert "| SKIPPED | 1 |" in (tmp_path / "t.md").read_text()
    exported = harness.export(tmp_path / "t.json", tmp_path / "out")
    assert [p.name for p in exported] == ["t.json", "t.md"]
    with pytest.raises(SystemExit, match="not overwriting"):
        harness.export(tmp_path / "t.json", tmp_path / "out")
    (tmp_path / "t.md").unlink()  # half a report: nothing is copied
    with pytest.raises(SystemExit, match="missing"):
        harness.export(tmp_path / "t.json", tmp_path / "out2")
    assert not (tmp_path / "out2").exists()


def test_ok_never_treats_skipped_as_caught() -> None:
    def report(**counts: int) -> dict[str, Any]:
        return {"counts": {s: counts.get(s, 0) for s in harness.STATUSES}, "source_unchanged": True}

    assert not harness.ok(report(SKIPPED=1))  # nothing verified is not a passing run
    assert harness.ok(report(CAUGHT=1, SKIPPED=1))
    for bad in ("NOT_CAUGHT", "BASELINE_FAILED", "ERROR", "UNVERIFIED"):
        assert not harness.ok(report(CAUGHT=1, **{bad: 1}))
    assert not harness.ok(report(CAUGHT=1) | {"source_unchanged": False})
    assert not harness.ok(report(CAUGHT=1) | {"git_unchanged": False})


def test_classify_rules() -> None:
    def o(state: str, exc: str = "", detail: str = "", where: str = "tests/t.py") -> dict[str, str]:
        return {
            "state": state,
            "exc": exc,
            "message": "",
            "text": "",
            "detail": detail,
            "where": where,
        }

    def c(outcomes: dict[str, dict[str, str]], expect: str, code: int = 1) -> str:
        return harness.classify(outcomes, expect, code, {"tests/t.py"})[0]

    assert c({}, "x") == "ERROR"
    assert c({"t": o("error", "error")}, "x") == "ERROR"
    assert c({"t": o("failed", "ImportError", "x")}, "x") == "ERROR"
    assert c({"t": o("failed", "AssertionError", "has x")}, "x") == "CAUGHT"
    assert c({"t": o("failed", "Failed", "DID NOT RAISE")}, "RAISE") == "CAUGHT"
    assert c({"t": o("failed", "AssertionError", "has x", where="app/a.py")}, "x") == "ERROR"
    assert c({"t": o("failed", "AssertionError", "has x")}, "x", code=2) == "ERROR"
    assert c({"t": o("failed", "AssertionError", "y")}, "x") == "UNVERIFIED"
    assert c({"t": o("skipped", "skipped")}, "x", code=0) == "UNVERIFIED"
    assert c({"t": o("passed")}, "x", code=0) == "NOT_CAUGHT"
    assert c({"t": o("passed")}, "x", code=3) == "ERROR"


def test_catalog_matches_this_checkout() -> None:
    assert len(MUTATIONS) == 18 and len({m.id for m in MUTATIONS}) == 18
    source = (harness.API_DIR / BENCH).read_text()
    for m in MUTATIONS:
        assert m.expect and m.platform in (None, LINUX) and m.description and m.rationale, m.id
        for node in m.tests:
            assert node.startswith(f"{BENCH}::"), m.id
            assert f"def {node.split('::')[-1].split('[')[0]}(" in source, m.id
        if isinstance(m.apply, Sub):  # the edit still applies to today's code
            assert (harness.API_DIR / m.apply.rel).read_text().count(m.apply.old) == m.apply.count
            assert m.files == (m.apply.rel,), m.id
        if isinstance(m.apply, EditJson):
            assert m.files == (result_rel(m.apply.name),), m.id
            assert (harness.API_DIR / m.files[0]).is_file(), m.id
    assert [m.id for m in MUTATIONS if m.platform] == ["score-drift"]
    assert LINUX == benchmark.RESULTS_PLATFORM
    assert harness.platform_tag() == benchmark.platform_tag()


def test_score_drift_is_invisible_to_every_platform_free_check() -> None:
    """score-drift is Linux-only because no check but the strict one may see it: the platform-free
    tests must pass with its edit applied, or a macOS SKIPPED would hide a guard that runs there."""
    # The probe below runs today's platform-free readers of the committed files; a new reader must
    # join it (or the edit must move), so list every function that reads them.
    tree = ast.parse((harness.API_DIR / BENCH).read_text())
    readers = {
        fn.name
        for fn in tree.body
        if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef)
        and {"_committed", "result_path"}
        & {getattr(n, "id", getattr(n, "attr", None)) for n in ast.walk(fn)}
    }
    assert readers == {
        "_committed",
        MATCHES.split("::")[-1],
        RECONCILE.split("::")[-1],
        "test_committed_scores_reproduce_exactly",
    }, readers
    drift = next(m for m in MUTATIONS if m.id == "score-drift")
    probe = dataclasses.replace(
        drift, tests=(f"{MATCHES}[400-60]", f"{RECONCILE}[400-60]"), expect="x", platform=None
    )
    row = rows(harness.run(harness.API_DIR, [probe], extra=(), facts=None))[0]
    assert row["status"] == "NOT_CAUGHT", row
