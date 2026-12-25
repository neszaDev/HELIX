"""Mutation harness for the retrieval benchmark tests. See README.md beside this file.

Each mutation is applied to its own fresh temporary copy of api/, and only its target tests run
there. The real checkout is never edited, and it is hashed before and after to prove that. Run
from api/:

    uv run python -m evals.mutation.harness run [--only ID ...]
    uv run python -m evals.mutation.harness list
    uv run python -m evals.mutation.harness export REPORT.json DEST_DIR
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evals.mutation.mutations import (
    BASELINE_TESTS,
    MUTATIONS,
    Mutation,
    RunPy,
    baseline_facts,
)

STATUSES = ("CAUGHT", "NOT_CAUGHT", "BASELINE_FAILED", "SKIPPED", "ERROR", "UNVERIFIED")
# A target "fails" only through an assertion: pytest.raises' DID NOT RAISE surfaces as Failed.
DETECTING = {"AssertionError", "Failed"}
PREFIX = "helix-mutation-"
STATE = {"error": "error", "failure": "failed", "skipped": "skipped"}  # checked in this order
SKIP_NAMES = {".venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
API_DIR = Path(__file__).resolve().parents[2]
REPORTS = Path(__file__).resolve().parent / "reports"
VERSIONED = ("fastembed", "numpy", "onnxruntime", "pypdf", "pytest", "tokenizers")
# addopts cleared so verbosity is exactly what each call asks for (collect -q prints node ids).
PYTEST = [
    "-m",
    "pytest",
    "--noconftest",
    "-p",
    "no:randomly",
    "-p",
    "no:cacheprovider",
    "-o",
    "addopts=",
]
FactsFn = Callable[[Path, RunPy], tuple[dict[str, Any], list[str]]]


def platform_tag() -> str:
    """Same as benchmark.platform_tag(), without importing the app into the harness."""
    return f"{platform.system()}-{platform.machine()}"


def skipper(root: Path) -> Callable[[str, list[str]], set[str]]:
    """Never copied or hashed: caches, the venv and secrets anywhere; the model cache (root/models)
    and harness reports (root/evals/mutation/reports) at their own place only."""
    top = root.resolve()

    def skip(directory: str, names: list[str]) -> set[str]:
        here = Path(directory).resolve()
        out = {n for n in names if n in SKIP_NAMES or n == ".env" or n.startswith(".env.")}
        if here == top:
            out |= {"models"} & set(names)
        if here == top / "evals" / "mutation":
            out |= {"reports"} & set(names)
        return out

    return skip


def tree_digest(root: Path) -> dict[str, str]:
    """sha256 of every file under root, minus what `skipper` leaves out, keyed by relative path."""
    out = {}
    skip = skipper(root)
    for directory, dirs, files in os.walk(root):
        ignored = skip(directory, dirs + files)
        dirs[:] = sorted(d for d in dirs if d not in ignored)
        for name in sorted(f for f in files if f not in ignored):
            path = Path(directory) / name
            if not path.is_symlink():
                out[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def remove_copy(path: Path) -> None:
    """Delete a copy this harness made, and nothing else."""
    base = Path(tempfile.gettempdir()).resolve()
    if path.is_symlink() or path.resolve().parent != base or not path.name.startswith(PREFIX):
        raise RuntimeError(f"refusing to delete {path}: not a harness temp copy")
    shutil.rmtree(path)


@contextmanager
def isolated_copy(api_dir: Path) -> Iterator[Path]:
    """A fresh copy at <tmp>/helix-mutation-*/api, removed on exit, error or interrupt."""
    if Path(tempfile.gettempdir()).resolve().is_relative_to(api_dir.resolve()):
        raise RuntimeError(f"temp dir {tempfile.gettempdir()} is inside the source; set TMPDIR")
    root = Path(tempfile.mkdtemp(prefix=PREFIX))
    try:
        shutil.copytree(api_dir, root / "api", ignore=skipper(api_dir), symlinks=True)
        yield root / "api"
    finally:
        remove_copy(root)


def child_env(copy: Path, models: str) -> dict[str, str]:
    """A minimal environment: no inherited secrets, imports resolve to the copy."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(copy.parent),
        "TMPDIR": tempfile.gettempdir(),
        "PYTHONPATH": str(copy),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "MODELS_DIR": models,
    }


@dataclass
class Ctx:
    copy: Path
    python: str
    models: str
    timeout: float

    def run(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603  (fixed argv, no shell)
            [self.python, *args],
            cwd=self.copy,
            env=child_env(self.copy, self.models),
            capture_output=True,
            text=True,
            timeout=self.timeout,
            check=False,
        )

    def run_py(self, code: str) -> str:
        done = self.run(["-c", code])
        if done.returncode:
            raise RuntimeError(f"python -c failed ({done.returncode}): {done.stderr[-500:]}")
        return done.stdout

    def scrub(self, text: str) -> str:
        """Local paths out of anything a report keeps: the temp root (pytest prints it resolved)
        and the home directory."""
        for root, label in (
            (str(self.copy.parent.resolve()), "<tmp>"),
            (str(self.copy.parent), "<tmp>"),
            (str(Path.home().resolve()), "~"),
            (str(Path.home()), "~"),
        ):
            text = text.replace(root, label)
        return text

    @property
    def basetemp(self) -> str:
        return f"--basetemp={self.copy.parent / 'pytest'}"  # pytest's tmp_path stays in the copy


def collect(ctx: Ctx, files: Sequence[str]) -> tuple[int, list[str]]:
    done = ctx.run([*PYTEST, ctx.basetemp, "--collect-only", "-q", *files])
    return done.returncode, [line for line in done.stdout.splitlines() if "::" in line]


def selects(node: str, collected: Sequence[str]) -> bool:
    return any(c == node or ("[" not in node and c.startswith(node + "[")) for c in collected)


def crash(text: str) -> tuple[str, str]:
    """(file, exception type) from a longrepr's last line: 'tests/x.py:12: AssertionError'."""
    lines = [line for line in text.strip().splitlines() if line.strip()]
    m = re.fullmatch(r"(.+):\d+: ([\w.]+)", lines[-1].strip()) if lines else None
    return (m.group(1), m.group(2).rsplit(".", 1)[-1]) if m else ("unknown", "unknown")


def explanation(text: str) -> str:
    """pytest's 'E ' lines: the assertion explanation, without the printed test source."""
    return "\n".join(line[1:].strip() for line in text.splitlines() if line.startswith("E "))


def parse_junit(xml: Path, nodes: Sequence[str]) -> dict[str, dict[str, str]]:
    """Outcome of every testcase that one of `nodes` selected, keyed by test name."""
    names = [n.split("::")[-1] for n in nodes]
    out = {}
    for case in ET.parse(xml).getroot().iter("testcase"):  # noqa: S314  (our own pytest's file)
        name = case.get("name", "")
        if not any(name == t or ("[" not in t and name.startswith(t + "[")) for t in names):
            continue
        el = next((case.find(t) for t in STATE if case.find(t) is not None), None)
        if el is None:
            out[name] = {"state": "passed", "exc": "", "where": "", "detail": "", "message": ""}
            continue
        text = el.text or ""
        where, exc = crash(text) if el.tag == "failure" else ("", el.tag)
        out[name] = {
            "state": STATE[el.tag],
            "exc": exc,
            "where": where,
            "detail": explanation(text),
            "message": el.get("message", ""),
        }
    return out


def classify(
    outcomes: dict[str, dict[str, str]], expect: str, exit_code: int, files: set[str]
) -> tuple[str, str]:
    """CAUGHT only when a target failed through an assertion raised in the target test file, pytest
    exited 1, and the assertion explanation (not the printed source) matches `expect`."""
    if not outcomes:
        return "ERROR", "target test did not run (collection, import or selection failure)"
    for name, o in outcomes.items():
        if o["state"] == "error":
            return "ERROR", f"{name}: setup or collection error, not an assertion"
        if o["state"] == "failed" and o["exc"] not in DETECTING:
            return "ERROR", f"{name}: failed with {o['exc']}, not an assertion"
        if o["state"] == "failed" and o["where"] not in files:
            return "ERROR", f"{name}: {o['exc']} raised in {o['where']}, not in the target test"
    failed = {n: o for n, o in outcomes.items() if o["state"] == "failed"}
    if failed:
        if exit_code != 1:
            return "ERROR", f"pytest exited {exit_code}, not 1; failure not attributable"
        if any(re.search(expect, o["detail"]) for o in failed.values()):
            return "CAUGHT", f"{', '.join(failed)} failed as expected"
        return "UNVERIFIED", f"{', '.join(failed)} failed, but not with {expect!r}"
    if all(o["state"] == "skipped" for o in outcomes.values()):
        return "UNVERIFIED", "target skipped although the platform matches"
    if exit_code != 0:
        return "ERROR", f"pytest exited {exit_code} although every target passed"
    return "NOT_CAUGHT", "every target test passed with the mutation applied"


def run_targets(ctx: Ctx, nodes: Sequence[str]) -> dict[str, Any]:
    xml = ctx.copy.parent / "junit.xml"
    start = time.monotonic()
    try:
        done = ctx.run([*PYTEST, ctx.basetemp, f"--junitxml={xml}", *nodes])
    except subprocess.TimeoutExpired:
        return {"timeout": True, "duration_s": round(time.monotonic() - start, 1)}
    junit_error = ""
    try:
        outcomes = parse_junit(xml, nodes) if xml.exists() else {}
    except ET.ParseError as e:  # a child cut short mid-write: nothing in it is attributable
        outcomes, junit_error = {}, f"junit report unreadable: {e}"
    xml.unlink(missing_ok=True)
    return {
        "timeout": False,
        "junit_error": junit_error,
        "exit_code": done.returncode,
        "duration_s": round(time.monotonic() - start, 1),
        "outcomes": outcomes,
        "stderr_tail": ctx.scrub(done.stderr[-500:]),
        "command": "python "
        + " ".join([*PYTEST, "--basetemp=<tmp>/pytest", "--junitxml=<tmp>/junit.xml", *nodes]),
    }


def _summary(outcomes: dict[str, dict[str, str]], scrub: Callable[[str], str]) -> dict[str, str]:
    return {
        n: o["state"] + (f": {scrub(o['detail'])[:400]}" if o["detail"] else "")
        for n, o in outcomes.items()
    }


def baseline(
    api_dir: Path,
    mutations: Sequence[Mutation],
    ctx_args: dict[str, Any],
    here: str,
    probe: str,
    extra: Sequence[str],
    facts: FactsFn | None,
) -> dict[str, Any]:
    """Run every eligible target on the unmodified copy. Any problem invalidates the run."""
    eligible = [m for m in mutations if m.platform in (None, here)]
    nodes = list(dict.fromkeys([*extra, *(n for m in eligible for n in m.tests)]))
    report: dict[str, Any] = {"tests": nodes, "problems": [], "missing": {}}
    with isolated_copy(api_dir) as copy:
        ctx = Ctx(copy, **ctx_args)
        try:
            _check_baseline(ctx, report, nodes, extra, eligible, probe, facts)
        except Exception as e:  # reported as a failed baseline, never hidden
            report["problems"].append(f"baseline check failed: {ctx.scrub(str(e))[:500]}")
    report["status"] = "FAILED" if report["problems"] else "PASS"
    return report


def _check_baseline(
    ctx: Ctx,
    report: dict[str, Any],
    nodes: list[str],
    extra: Sequence[str],
    eligible: list[Mutation],
    probe: str,
    facts: FactsFn | None,
) -> None:
    copy = ctx.copy
    where = ctx.run_py(f"import {probe} as m; print(m.__file__)").strip()
    report["imports_from_copy"] = Path(where).resolve().is_relative_to(copy.resolve())
    if not report["imports_from_copy"]:
        report["problems"].append(ctx.scrub(f"{probe} imported from {where}, not the copy"))
    files = sorted({n.split("::")[0] for n in nodes})
    code, collected = collect(ctx, files)
    report["collected"] = len(collected)
    if code or not collected:
        report["problems"].append(f"collection of {files} exited {code}, {len(collected)} tests")
    lost = [n for n in extra if not selects(n, collected)]
    if lost:
        report["problems"].append(f"baseline tests not found: {lost}")
    for m in eligible:
        missing = [n for n in m.tests if not selects(n, collected)]
        if missing:
            report["missing"][m.id] = missing
    nodes = [n for n in nodes if selects(n, collected)]
    if facts:
        report["facts"], problems = facts(copy, ctx.run_py)
        report["problems"] += problems
    result: dict[str, Any] = (
        run_targets(ctx, nodes) if nodes else {"timeout": False, "outcomes": {}}
    )
    report |= {k: v for k, v in result.items() if k != "outcomes"}
    report["outcomes"] = _summary(result.get("outcomes", {}), ctx.scrub)
    if result["timeout"]:
        report["problems"].append("baseline run timed out")
    if result.get("junit_error"):
        report["problems"].append(result["junit_error"])
    bad = [n for n, o in result.get("outcomes", {}).items() if o["state"] != "passed"]
    if bad:
        report["problems"].append(f"not passing on the unmodified copy: {bad}")
    expected = {c for c in collected if any(selects(n, [c]) for n in nodes)}
    if len(result.get("outcomes", {})) < len(expected):
        report["problems"].append("fewer baseline tests ran than were collected")


def mutate(api_dir: Path, m: Mutation, ctx_args: dict[str, Any]) -> dict[str, Any]:
    with isolated_copy(api_dir) as copy:
        ctx = Ctx(copy, **ctx_args)
        out = _mutate_copy(ctx, m)
        return out | {"reason": ctx.scrub(out["reason"]), "copy": str(copy)}


def _mutate_copy(ctx: Ctx, m: Mutation) -> dict[str, Any]:
    copy = ctx.copy
    before = tree_digest(copy)
    try:
        change = m.apply(copy, ctx.run_py)
    except Exception as e:
        return {"status": "ERROR", "reason": f"mutation not applied: {e}"}
    after = tree_digest(copy)
    changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    out: dict[str, Any] = {"change": change, "files_modified": changed}
    if set(changed) != set(m.files):
        return out | {
            "status": "ERROR",
            "reason": f"edit changed {changed}, expected {sorted(m.files)}",
        }
    try:
        code, collected = collect(ctx, sorted({n.split("::")[0] for n in m.tests}))
    except subprocess.TimeoutExpired:
        return out | {"status": "ERROR", "reason": f"collection timed out after {ctx.timeout:g}s"}
    out["collect_check"] = {"exit_code": code, "collected": len(collected)}
    result = run_targets(ctx, m.tests)
    out |= {k: v for k, v in result.items() if k != "outcomes"}
    if result["timeout"]:
        return out | {"status": "ERROR", "reason": f"timed out after {ctx.timeout:g}s"}
    if result["junit_error"]:
        return out | {"status": "ERROR", "reason": result["junit_error"]}
    out["outcomes"] = _summary(result["outcomes"], ctx.scrub)
    files = {n.split("::")[0] for n in m.tests}
    status, reason = classify(result["outcomes"], m.expect, result["exit_code"], files)
    if code and status == "CAUGHT":  # the target failed, but the module no longer collects
        status, reason = "ERROR", f"collection exited {code}; failure not attributable"
    return out | {"status": status, "reason": reason}


def run(
    api_dir: Path,
    mutations: Sequence[Mutation],
    *,
    python: str = sys.executable,
    models: str | None = None,
    timeout: float = 900,
    here: str | None = None,
    probe: str = "app.modules.evaluations.benchmark",
    extra: Sequence[str] = BASELINE_TESTS,
    facts: FactsFn | None = baseline_facts,
) -> dict[str, Any]:
    """Baseline, then every mutation in its own copy. Returns the report as a dict."""
    here = here or platform_tag()
    ctx_args = {
        "python": python,
        "models": models or os.environ.get("MODELS_DIR") or str(api_dir / "models"),
        "timeout": timeout,
    }
    before = tree_digest(api_dir)
    tracked = [API_DIR / "evals/mutation/harness.py", API_DIR / "evals/mutation/mutations.py"]
    harness_files = {
        str(f.relative_to(API_DIR)): hashlib.sha256(f.read_bytes()).hexdigest() for f in tracked
    }
    for m in mutations:
        for target in m.tests:
            rel = target.split("::")[0]
            harness_files[rel] = before.get(rel, "missing")
    base = baseline(api_dir, mutations, ctx_args, here, probe, extra, facts)
    rows = []
    for m in mutations:
        row: dict[str, Any] = {
            "id": m.id,
            "description": m.description,
            "rationale": m.rationale,
            "target_files": list(m.files),
            "tests": list(m.tests),
            "expect": m.expect,
            "platform": m.platform or "any",
            "expected": "CAUGHT",
        }
        start = time.monotonic()
        if base["status"] != "PASS":
            row |= {"status": "BASELINE_FAILED", "reason": "baseline failed; mutation not run"}
        elif m.platform not in (None, here):
            row |= {
                "status": "SKIPPED",
                "reason": f"needs {m.platform}; this is {here}; not caught, not run",
            }
        elif m.id in base["missing"]:
            row |= {"status": "ERROR", "reason": f"target test not found: {base['missing'][m.id]}"}
        else:
            row |= mutate(api_dir, m, ctx_args)
        copy = row.pop("copy", None)
        row["cleanup"] = (
            "n/a" if copy is None else ("removed" if not Path(copy).exists() else "LEFT BEHIND")
        )
        row["wall_s"] = round(time.monotonic() - start, 1)
        rows.append(row)
    counts = Counter(r["status"] for r in rows)
    return {
        "platform": here,
        "python": platform.python_version(),
        "baseline": base,
        "mutations": rows,
        "counts": {s: counts.get(s, 0) for s in STATUSES},
        "total": len(rows),
        "source_digest": hashlib.sha256(json.dumps(before, sort_keys=True).encode()).hexdigest(),
        "harness_files": harness_files,
        "source_unchanged": tree_digest(api_dir) == before,
    }


def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(  # noqa: S603
            ["git", "-C", str(API_DIR), *args],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def versions() -> dict[str, str]:
    out = {"python": platform.python_version()}
    for name in VERSIONED:
        try:
            out[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            out[name] = "not installed"
    return out


def ok(report: dict[str, Any]) -> bool:
    """At least one mutation caught and no problem found. SKIPPED is never counted as caught."""
    bad = ("NOT_CAUGHT", "BASELINE_FAILED", "ERROR", "UNVERIFIED")
    return (
        report["counts"]["CAUGHT"] > 0
        and report["source_unchanged"]
        and report.get("git_unchanged", True) is not False
        and not any(report["counts"][s] for s in bad)
    )


def markdown(r: dict[str, Any]) -> str:
    c = r["counts"]
    lines = [
        f"# Retrieval benchmark mutation run {r['run_id']}",
        "",
        "Generated by `evals/mutation/harness.py`. This is new-harness evidence; the historical",
        "2026-12-25 record is `evals/results/retrieval-v2-mutation-check.txt`.",
        "",
        f"- Commit: {r['git']['commit']} · branch: {r['git']['branch']}",
        f"- Tree before the run: {r['git']['status']}",
        f"- Platform: {r['platform']} · Python {r['python']}",
        f"- Versions: {', '.join(f'{k} {v}' for k, v in r['versions'].items())}",
        f"- Baseline: **{r['baseline']['status']}** ({len(r['baseline']['outcomes'])} tests)",
        f"- Real checkout unchanged (file hashes): {r['source_unchanged']}",
        f"- git status unchanged: {r.get('git_unchanged')}",
        "",
        "| Status | Count |",
        "|---|---|",
        *(f"| {s} | {c[s]} |" for s in STATUSES),
        f"| total | {r['total']} |",
        "",
        "SKIPPED means not run on this platform: it is not caught and is not counted as caught.",
        "",
    ]
    if r["baseline"]["problems"]:
        lines += ["## Baseline problems", "", *(f"- {p}" for p in r["baseline"]["problems"]), ""]
    lines += ["| Mutation | Platform | Status | Target | Seconds |", "|---|---|---|---|---|"]
    for m in r["mutations"]:
        target = ", ".join(t.split("::")[-1] for t in m["tests"])
        lines.append(f"| {m['id']} | {m['platform']} | {m['status']} | {target} | {m['wall_s']} |")
    for m in r["mutations"]:
        lines += [
            "",
            f"## {m['id']}: {m['status']}",
            "",
            f"{m['description']}. Why it matters: {m['rationale']}.",
            "",
        ]
        for key in (
            "reason",
            "change",
            "files_modified",
            "command",
            "exit_code",
            "collect_check",
            "outcomes",
            "cleanup",
        ):
            if key in m:
                lines.append(f"- {key}: `{json.dumps(m[key], ensure_ascii=False)}`")
    return "\n".join(lines) + "\n"


def export(report: Path, dest: Path) -> list[Path]:
    """Copy a reviewed report (JSON and Markdown) into dest; never overwrite."""
    data = json.loads(report.read_text())  # refuses a file that is not valid JSON
    if set(data.get("counts", {})) != set(STATUSES):
        raise SystemExit(f"{report} is not a mutation harness report")
    out = []
    for src in (report, report.with_suffix(".md")):
        if not src.is_file():
            raise SystemExit(f"{src} is missing; nothing exported")
        target = dest / src.name
        if target.exists():
            raise SystemExit(f"{target} exists; not overwriting")
        out.append(target)
    dest.mkdir(parents=True, exist_ok=True)
    for src, target in zip((report, report.with_suffix(".md")), out, strict=True):
        shutil.copyfile(src, target)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="baseline, then each mutation in its own temporary copy")
    r.add_argument("--only", nargs="+", metavar="ID", help="run only these mutations")
    r.add_argument("--reports-dir", type=Path, default=REPORTS)
    r.add_argument("--timeout", type=float, default=900, help="seconds per pytest run")
    sub.add_parser("list", help="print the catalog")
    e = sub.add_parser("export", help="copy a reviewed report into the repository")
    e.add_argument("report", type=Path)
    e.add_argument("dest", type=Path)
    a = p.parse_args(argv)

    if a.cmd == "list":
        for m in MUTATIONS:
            print(f"{m.id:30} {m.platform or 'any':14} {m.tests[0].split('::')[-1]}")
        return 0
    if a.cmd == "export":
        for path in export(a.report, a.dest):
            print(f"exported {path}")
        return 0

    chosen = [m for m in MUTATIONS if not a.only or m.id in a.only]
    unknown = set(a.only or ()) - {m.id for m in MUTATIONS}
    if unknown:
        p.error(f"unknown mutation ids: {sorted(unknown)}")
    for sig in (signal.SIGTERM, signal.SIGHUP):  # exit through `finally`, so copies are removed
        signal.signal(sig, lambda n, _: sys.exit(128 + n))
    status_before = _git("status", "--porcelain")
    report = run(API_DIR, chosen, timeout=a.timeout)
    status_after = _git("status", "--porcelain")
    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + report["platform"]
    report = {
        "run_id": run_id,
        "git": {
            "commit": _git("rev-parse", "HEAD") or "unavailable (no git metadata)",
            "branch": _git("branch", "--show-current") or "unavailable",
            "status": "unavailable" if status_before is None else (status_before or "clean"),
        },
        "git_unchanged": None if status_before is None else status_before == status_after,
        "versions": versions(),
        **report,
    }
    a.reports_dir.mkdir(parents=True, exist_ok=True)
    out = a.reports_dir / f"{run_id}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    out.with_suffix(".md").write_text(markdown(report))
    print(" ".join(f"{s}={report['counts'][s]}" for s in STATUSES), f"total={report['total']}")
    print(f"baseline={report['baseline']['status']} source_unchanged={report['source_unchanged']}")
    print(f"report: {out}")
    return 0 if ok(report) else 1


if __name__ == "__main__":
    sys.exit(main())
