"""The retrieval benchmark mutation catalog: 18 regressions, each with the test that must catch it.

Recovered from the 2026-12-25 run recorded in evals/results/retrieval-v2-mutation-check.txt: every
edit below is the edit that file lists under "change:", except score-drift, which moved from rank 1
to rank 10 on 2026-12-25 (README.md, Platforms). Paths are relative to api/.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BENCH = "tests/test_retrieval_benchmark.py"
LINUX = "Linux-aarch64"  # benchmark.RESULTS_PLATFORM: where committed scores reproduce exactly
CONFIGS = ("c200-o30", "c400-o60", "c700-o100")

RunPy = Callable[[str], str]  # runs Python source in the isolated copy, returns its stdout


class MutationError(Exception):
    """The edit could not be applied exactly as defined."""


@dataclass(frozen=True)
class Mutation:
    id: str
    description: str
    rationale: str  # why surviving this edit would be a real regression
    files: tuple[str, ...]  # every file the edit changes, and only these
    apply: Callable[[Path, RunPy], str]  # edits the copy, returns the exact change made
    tests: tuple[str, ...]  # pytest node ids written to catch it
    expect: str  # regex over pytest's assertion explanation (E lines), never the source
    platform: str | None = None  # None: any platform


def target(api: Path, rel: str) -> Path:
    """The file to edit, refused if it is a symlink or resolves outside the copy."""
    path = api / rel
    if path.is_symlink() or not path.resolve().is_relative_to(api.resolve()):
        raise MutationError(f"{rel} is a symlink or leaves the copy; refusing to edit it")
    return path


@dataclass(frozen=True)
class Sub:
    """Replace `old` with `new` in one file; `old` must occur exactly `count` times."""

    rel: str
    old: str
    new: str
    count: int = 1

    def __call__(self, api: Path, _run: RunPy) -> str:
        path = target(api, self.rel)
        text = path.read_text()
        if text.count(self.old) != self.count:
            raise MutationError(
                f"{self.rel}: expected {self.count} of {self.old!r}, found {text.count(self.old)}"
            )
        path.write_text(text.replace(self.old, self.new))
        return f"{self.rel}: {self.old!r} -> {self.new!r}" + (
            f" (x{self.count})" if self.count > 1 else ""
        )


def result_rel(name: str) -> str:
    return f"evals/results/retrieval-v2-{name}.json"


def _dump(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _rewrite(api: Path, name: str, edit: Callable[[dict[str, Any]], None]) -> None:
    path = target(api, result_rel(name))
    text = path.read_text()
    data = json.loads(text)
    # benchmark.result_text's format; checked so the only byte change is the edit itself.
    if _dump(data) != text:
        raise MutationError(f"{result_rel(name)} does not round-trip; refusing to rewrite it")
    edit(data)
    path.write_text(_dump(data))


@dataclass(frozen=True)
class EditJson:
    name: str
    edit: Callable[[dict[str, Any]], None]
    what: str

    def __call__(self, api: Path, _run: RunPy) -> str:
        _rewrite(api, self.name, self.edit)
        return f"{result_rel(self.name)}: {self.what}"


CODE_FP = "from app.modules.evaluations.benchmark import code_fingerprint as f; print(f())"


def _set_code_hash(api: Path, names: tuple[str, ...], code: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", code):
        raise MutationError(f"code fingerprint is not a sha256: {code!r}")
    for name in names:
        _rewrite(api, name, lambda d: d["config"].update(code_sha256=code))


def stale_after_code_change(api: Path, run: RunPy) -> str:
    """A code change, then only the 400/60 file regenerated (its code hash updated)."""
    path = target(api, "app/modules/evaluations/metrics.py")
    path.write_text(path.read_text() + "\n# a later edit\n")
    _set_code_hash(api, ("c400-o60",), run(CODE_FP).strip())
    return "metrics.py: comment appended; only retrieval-v2-c400-o60.json given the new code_sha256"


def code_root_missing(api: Path, run: RunPy) -> str:
    """benchmark.py dropped from CODE_FILES, a scoring change, and every committed file given the
    new code hash, as if all three were regenerated."""
    Sub("app/modules/evaluations/benchmark.py", '    "modules/evaluations/benchmark.py",\n', "")(
        api, run
    )
    Sub(
        "app/modules/evaluations/benchmark.py",
        '"ndcg@5": round(ndcg_at_k(ranked, grades, 5), 4)',
        '"ndcg@5": round(ndcg_at_k(ranked, grades, 4), 4)',
    )(api, run)
    _set_code_hash(api, CONFIGS, run(CODE_FP).strip())
    return (
        "benchmark.py removed from CODE_FILES; ndcg@5 computed at 4; "
        "all three files given the new code_sha256"
    )


def flip_case_metric(d: dict[str, Any]) -> None:
    m = d["cases"][0]["metrics"]
    m["doc_recall@1"] = 0.0 if m["doc_recall@1"] else 1.0


def shift_score(d: dict[str, Any]) -> None:
    # The last hit: rank 1 is cross-checked by best_score on every platform; rank 10 by nothing.
    hit = d["cases"][0]["retrieved"][-1]
    hit["score"] = round(hit["score"] + 1e-4, 4)


def swap_ranking(d: dict[str, Any]) -> None:
    r = d["cases"][0]["retrieved"]
    i = next(j for j, h in enumerate(r) if h["doc"] != r[0]["doc"])
    r[0]["doc"], r[i]["doc"] = r[i]["doc"], r[0]["doc"]


def set_version(d: dict[str, Any]) -> None:
    d["config"]["versions"]["numpy"] = "2.5.4"


def zero_model_hash(d: dict[str, Any]) -> None:
    d["config"]["model_sha256"] = "0" * 64


BENCHMARK = "app/modules/evaluations/benchmark.py"
# Patterns read pytest's default-verbosity explanation. A block such as 'Differing items:' lists
# keys in set order, so a pattern that names one key allows other lines before it.
MATCHES = f"{BENCH}::test_committed_result_matches_this_benchmark"
RECONCILE = f"{BENCH}::test_committed_summaries_reconcile_with_their_cases"
MODEL_FP = f"{BENCH}::test_model_fingerprint_hashes_the_loaded_snapshot_only"
CLOSURE = f"{BENCH}::test_code_fingerprint_covers_every_app_module_the_benchmark_imports"

MUTATIONS: tuple[Mutation, ...] = (
    Mutation(
        "threshold",
        "default similarity threshold changed",
        "committed results would describe a threshold the product no longer uses",
        ("app/core/config.py",),
        Sub(
            "app/core/config.py",
            "similarity_threshold: float = 0.60",
            "similarity_threshold: float = 0.65",
        ),
        (MATCHES,),
        r"Differing items:\n(?:\{[^\n]*\n)*?\{'threshold': 0\.6\} != \{'threshold': 0\.65\}",
    ),
    Mutation(
        "sweep-grid",
        "threshold sweep grid changed",
        "the committed sweep would no longer be the grid the runner sweeps",
        ("app/modules/evaluations/runner.py",),
        Sub("app/modules/evaluations/runner.py", "for i in range(11)]", "for i in range(10)]"),
        (MATCHES,),
        r"Differing items:\n(?:\{[^\n]*\n)*?\{'sweep': \[",
    ),
    Mutation(
        "code-input-missing",
        "a score-relevant file left out of the code fingerprint",
        "a chunking change would no longer mark the committed results stale",
        (BENCHMARK,),
        Sub(BENCHMARK, '    "modules/ingestion/chunk.py",\n', ""),
        (CLOSURE,),
        r"Extra items in the left set:\n'modules/ingestion/chunk\.py'",
    ),
    Mutation(
        "version-missing",
        "a library left out of the versions block",
        "a pypdf upgrade could change extraction without any recorded version changing",
        (BENCHMARK,),
        Sub(BENCHMARK, '"onnxruntime", "pypdf", "tokenizers")', '"onnxruntime", "tokenizers")'),
        (f"{BENCH}::test_versions_come_from_the_running_environment",),
        r"Extra items in the left set:\n'pypdf'",
    ),
    Mutation(
        "version-changed",
        "a library version differs from the one the results were made with",
        "results made with another numpy would pass as current",
        (result_rel("c400-o60"),),
        EditJson("c400-o60", set_version, "versions.numpy -> 2.5.4"),
        (f"{MATCHES}[400-60]",),
        r"Differing items:\n\{'numpy': '2\.5\.4'\} != \{'numpy': ",
    ),
    Mutation(
        "model-fp-not-recursive",
        "model fingerprint skips nested files",
        "the ONNX weights sit in a subfolder; a weight change would go unnoticed",
        (BENCHMARK,),
        Sub(BENCHMARK, 'snapshot.rglob("*")', 'snapshot.glob("*")'),
        (MODEL_FP,),
        r"assert '([0-9a-f]{64})' != '\1'\n\+\s+where '\1' = <function model_fingerprint",
    ),
    Mutation(
        "model-fp-wrong",
        "committed model fingerprint differs from the loaded model",
        "results from another model snapshot would pass as current",
        (result_rel("c700-o100"),),
        EditJson("c700-o100", zero_model_hash, "model_sha256 -> 000…"),
        (f"{MATCHES}[700-100]",),
        r"Differing items:\n\{'model_sha256': '0{64}'\} != "
        r"\{'model_sha256': '[0-9a-f]{64}'\}\nUse -v",
    ),
    Mutation(
        "stale-after-code-change",
        "code changed, only 400/60 regenerated (200/30 and 700/100 stale)",
        "two of three committed files would describe code that no longer exists",
        ("app/modules/evaluations/metrics.py", result_rel("c400-o60")),
        stale_after_code_change,
        (f"{MATCHES}[200-30]",),
        r"Differing items:\n\{'code_sha256': '[0-9a-f]{64}'\} != "
        r"\{'code_sha256': '[0-9a-f]{64}'\}\nUse -v",
    ),
    Mutation(
        "stale-200",
        "200/30 case metric no longer matches its summary",
        "a hand-edited or partly regenerated 200/30 file would pass",
        (result_rel("c200-o30"),),
        EditJson("c200-o30", flip_case_metric, "cases[0].metrics.doc_recall@1 flipped"),
        (f"{RECONCILE}[200-30]",),
        r"Differing items:\n\{'positives': \{[^\n]*'doc_recall@1': ",
    ),
    Mutation(
        "stale-700",
        "700/100 case metric no longer matches its summary",
        "a hand-edited or partly regenerated 700/100 file would pass",
        (result_rel("c700-o100"),),
        EditJson("c700-o100", flip_case_metric, "cases[0].metrics.doc_recall@1 flipped"),
        (f"{RECONCILE}[700-100]",),
        r"Differing items:\n\{'positives': \{[^\n]*'doc_recall@1': ",
    ),
    Mutation(
        "boundary-gt",
        "threshold compared with > instead of >=",
        "the benchmark would drop chunks that search_knowledge keeps",
        (BENCHMARK,),
        Sub(BENCHMARK, ">= threshold", "> threshold", count=3),
        (f"{BENCH}::test_threshold_boundary_matches_search_knowledge[equal]",),
        r"grounded at the boundary\nassert \(False is True\)",
    ),
    Mutation(
        "chance-pool",
        "chance baseline pool off by one chunk",
        "the random-ranking baseline every recall is compared with would be wrong",
        (BENCHMARK,),
        Sub(BENCHMARK, "    total = sum(pool.values())\n", "    total = sum(pool.values()) + 1\n"),
        (f"{BENCH}::test_chance_baseline_uses_the_case_tenants_visible_pool",),
        r"Differing items:\n\{'chance_doc_recall@\d+': ",
    ),
    Mutation(
        "grouping",
        "groups summarize all rows instead of the group's",
        "per-category, language and tenant numbers would all equal the overall numbers",
        (BENCHMARK,),
        Sub(
            BENCHMARK,
            "{v: summarize([r for r in rows if r[field] == v]) for v in values}",
            "{v: summarize(rows) for v in values}",
        ),
        (f"{BENCH}::test_groups_split_rows_by_category_language_and_tenant",),
        r"by_category\.semantic\nassert 3 == 2",
    ),
    Mutation(
        "unreadable-no-answer-dropped",
        "unreadable no-answer rows dropped from their outcomes",
        "the two unreadable false positives (v2-na-013, v2-na-016) would vanish from the report",
        (BENCHMARK,),
        Sub(
            BENCHMARK,
            "            **_families(unreadable),\n",
            '            **_families([r for r in unreadable if "grounded" in r["metrics"]]),\n',
        ),
        (f"{BENCH}::test_summaries_keep_metric_families_apart",),
        r"unreadable no_answer\nassert None == ",
    ),
    Mutation(
        "score-drift",
        "the rank-10 committed score of one case shifted by 1e-4 (only the strict test sees it)",
        "committed scores that the model no longer produces would pass; below rank 1 no "
        "platform-free check reads a score, so only the strict byte-for-byte test, which runs "
        "on Linux aarch64 only, can see it",
        (result_rel("c400-o60"),),
        EditJson("c400-o60", shift_score, "cases[0].retrieved[-1].score + 0.0001"),
        (f"{BENCH}::test_committed_scores_reproduce_exactly[400-60]",),
        r"400/60: committed file differs",
        platform=LINUX,
    ),
    Mutation(
        "code-root-missing",
        "benchmark.py left out of the code fingerprint, then a scoring change",
        "a scoring change in benchmark.py would leave every committed file looking current",
        (BENCHMARK, *(result_rel(n) for n in CONFIGS)),
        code_root_missing,
        (CLOSURE,),
        r"Extra items in the left set:\n'modules/evaluations/benchmark\.py'",
    ),
    Mutation(
        "model-fp-links-allowed",
        "model fingerprint silently skips linked directories and dangling links",
        "files behind a linked directory would be left out of the model hash",
        (BENCHMARK,),
        Sub(
            BENCHMARK,
            "        if path.is_symlink() and not path.is_file():\n",
            "        if False:\n",
        ),
        (MODEL_FP,),
        r"Failed: DID NOT RAISE RuntimeError",
    ),
    Mutation(
        "retrieved-tampered",
        "a case's ranking edited without its metrics",
        "a committed ranking that its own metrics contradict would pass",
        (result_rel("c400-o60"),),
        EditJson(
            "c400-o60",
            swap_ranking,
            "cases[0].retrieved: first doc swapped with the next different doc",
        ),
        (f"{RECONCILE}[400-60]",),
        r"\('v2-ex-001', 'doc_recall@\d+'\)\nassert ",
    ),
)

# Run on the unmodified copy before any mutation, beside every target: the committed files must
# match this checkout's code, model, dataset and settings, or no mutation result means anything.
BASELINE_TESTS = (MATCHES, RECONCILE)


def baseline_facts(api: Path, run: RunPy) -> tuple[dict[str, Any], list[str]]:
    """Result file digests and fingerprints, plus any mismatch that makes the baseline unusable."""
    import hashlib

    code = run(CODE_FP).strip()
    facts: dict[str, Any] = {"code_sha256_computed": code, "result_files": {}}
    problems = []
    for name in CONFIGS:
        raw = (api / result_rel(name)).read_bytes()
        config = json.loads(raw)["config"]
        facts["result_files"][result_rel(name)] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "code_sha256": config["code_sha256"],
            "model_sha256": config["model_sha256"],
            "platform": config["platform"],
            "dataset": json.loads(raw)["dataset"]["version"],
        }
        if config["code_sha256"] != code:
            problems.append(f"{result_rel(name)}: code_sha256 differs from this checkout's code")
    return facts, problems
