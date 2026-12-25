"""Retrieval dataset v2: label validation, metric maths, determinism and the DB pin."""

import ast
import importlib.metadata
import json
import math
import platform
import re
import shutil
import uuid
from pathlib import Path

import anyio
import numpy as np
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.infrastructure import embeddings
from app.modules.auth.models import User
from app.modules.documents import service as documents
from app.modules.documents.models import Document
from app.modules.evaluations import benchmark
from app.modules.evaluations.metrics import (
    chance_recall_at_k,
    mrr,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
)
from app.modules.evaluations.runner import SWEEP
from app.modules.rag.retrieve import Retrieved, retrieve
from app.modules.tools import search_knowledge as knowledge

CASES = benchmark.load_cases()
DOCS = benchmark.load_manifest()
CONFIGS = [(200, 30), (400, 60), (700, 100)]  # every committed result file


# --- dataset validation -----------------------------------------------------------------


def test_case_ids_are_unique_and_stable() -> None:
    ids = [c.id for c in CASES]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r"v2-[a-z]{2}-\d{3}", i) for i in ids)


def test_fields_use_known_values() -> None:
    for c in CASES:
        assert c.category in benchmark.CATEGORIES, c.id
        assert c.language in benchmark.LANGUAGES, c.id
        assert c.tenant in benchmark.TENANTS, c.id
        assert c.query.strip() and c.note.strip(), c.id
        assert all(label.grade in (1, 2) for label in c.relevant), c.id


def test_every_reference_is_a_manifest_document() -> None:
    for c in CASES:
        refs = [label.doc for label in c.relevant + c.excluded] + list(c.hard_negatives)
        assert all(ref in DOCS for ref in refs), c.id


def test_every_corpus_file_is_in_the_manifest() -> None:
    on_disk = {
        str(p.relative_to(benchmark.CORPUS_DIR)) for p in benchmark.CORPUS_DIR.glob("*/*.txt")
    }
    assert on_disk == {d.file for d in DOCS.values()}


def test_only_no_answer_and_metadata_cases_have_no_relevant_document() -> None:
    for c in CASES:
        if c.category == "no_answer":
            assert not c.relevant and not c.excluded, c.id
        elif not c.relevant:
            assert c.category == "metadata" and c.excluded, c.id


def test_evidence_is_in_the_labelled_document() -> None:
    for c in CASES:
        for label in c.relevant + c.excluded:
            assert benchmark.contains(benchmark.doc_text(label.doc), label.evidence), (
                c.id,
                label.doc,
            )


def test_evidence_survives_chunking_at_the_default_config() -> None:
    """A label whose evidence is in no chunk can never be found; such labels must not exist."""
    s = get_settings()
    chunks = benchmark.benchmark_index(s.chunk_tokens, s.chunk_overlap).index.chunks
    for c in CASES:
        for label in c.relevant:
            assert any(
                name == label.doc and benchmark.contains(text, label.evidence)
                for name, _, text in chunks
            ), (c.id, label.doc)


def test_chunk_sizes_above_400_tokens_still_differ() -> None:
    small = benchmark.benchmark_index(400, 60).index.chunks
    large = benchmark.benchmark_index(700, 100).index.chunks
    assert [t for _, _, t in small] != [t for _, _, t in large]


def test_relevant_documents_are_searchable_for_the_case_tenant() -> None:
    for c in CASES:
        for label in c.relevant:
            doc = DOCS[label.doc]
            assert doc.tenant == c.tenant and doc.status == "READY", (c.id, label.doc)


def test_excluded_documents_are_never_searchable_for_the_case() -> None:
    """An excluded source is another tenant's or not READY: it must not count as an answer."""
    for c in CASES:
        for label in c.excluded:
            doc = DOCS[label.doc]
            assert doc.tenant != c.tenant or doc.status != "READY", (c.id, label.doc)


def test_hard_negatives_are_searchable_and_lack_the_answer() -> None:
    for c in CASES:
        relevant = {label.doc for label in c.relevant}
        for ref in c.hard_negatives:
            doc = DOCS[ref]
            assert doc.tenant == c.tenant and doc.status == "READY", (c.id, ref)
            assert ref not in relevant, (c.id, ref)
            text = benchmark.doc_text(ref)
            assert not any(benchmark.contains(text, label.evidence) for label in c.relevant), (
                c.id,
                ref,
            )


def test_no_answer_queries_have_no_evidence_in_the_tenant_corpus() -> None:
    """A spot check that labels are not obviously wrong: no visible document holds a key term."""
    visible = {
        t: " ".join(
            benchmark.doc_text(d.id) for d in DOCS.values() if d.tenant == t and d.status == "READY"
        )
        for t in benchmark.TENANTS
    }
    lures = {"solar", "loyalty", "kitchen design", "instalment", "chiang mai", "โซลาร์", "เชียงใหม่"}
    for c in CASES:
        if c.category == "no_answer":
            text = visible[c.tenant].casefold()
            assert not any(w in c.query.casefold() and w in text for w in lures), c.id


def test_no_duplicate_queries_per_tenant() -> None:
    seen = set()
    for c in CASES:
        key = (c.tenant, " ".join(re.sub(r"[^\w\s]", "", c.query.casefold()).split()))
        assert key not in seen, c.id
        seen.add(key)


def test_the_dataset_file_is_canonical_json_lines() -> None:
    for line in benchmark.DATASET_PATH.read_text().splitlines():
        assert line == json.dumps(json.loads(line), ensure_ascii=False)


def test_checksum_covers_dataset_manifest_and_corpus(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = benchmark.checksum()
    assert first == benchmark.checksum() and len(first) == 64
    assert benchmark.version() == f"2-{first[:8]}"
    assert {"retrieval-v2.jsonl", "manifest.json"} <= set(benchmark.checksum_inputs())
    assert len(benchmark.checksum_inputs()) == len(DOCS) + 2
    # One changed byte in any corpus file changes the checksum.
    corpus = tmp_path / "corpus"
    shutil.copytree(benchmark.CORPUS_DIR, corpus)
    monkeypatch.setattr(benchmark, "CORPUS_DIR", corpus)
    assert benchmark.checksum() == first
    target = corpus / next(iter(DOCS.values())).file
    target.write_bytes(target.read_bytes() + b" ")
    assert benchmark.checksum() != first


def _app_imports(rel: str) -> set[str]:
    """App modules a file imports, as paths relative to APP_DIR."""
    found = set()
    for node in ast.walk(ast.parse((benchmark.APP_DIR / rel).read_text())):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, (rel, "relative import")  # none in app/; resolve if added
            names = [node.module or ""]
        for name in names:
            if name.startswith("app."):
                found.add(name.removeprefix("app.").replace(".", "/") + ".py")
    return found


def test_code_fingerprint_covers_every_app_module_the_benchmark_imports() -> None:
    """CODE_FILES is exactly the app import closure of benchmark.py, in sorted order."""
    assert list(benchmark.CODE_FILES) == sorted(benchmark.CODE_FILES)  # hashed in this order
    closure, todo = set(), ["modules/evaluations/benchmark.py"]
    while todo:
        rel = todo.pop()
        if rel in closure:
            continue
        closure.add(rel)
        if rel != "cli/seed.py":  # only PAGE_BREAK reaches the benchmark; its DB imports do not
            todo.extend(_app_imports(rel))
    assert closure == set(benchmark.CODE_FILES)


def test_code_fingerprint_changes_with_any_hashed_file(tmp_path: Path) -> None:
    for rel in benchmark.CODE_FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(benchmark.APP_DIR / rel, tmp_path / rel)
    first = benchmark.code_fingerprint(tmp_path)
    assert first == benchmark.code_fingerprint()
    for rel in benchmark.CODE_FILES:
        original = (tmp_path / rel).read_bytes()
        (tmp_path / rel).write_bytes(original + b"\n")
        assert benchmark.code_fingerprint(tmp_path) != first, rel
        (tmp_path / rel).write_bytes(original)


def _snapshot(root: Path, rev: str, blobs: Path) -> Path:
    snap = root / "models--x" / "snapshots" / rev
    (snap / "onnx").mkdir(parents=True)
    (snap / "onnx" / "model.onnx").symlink_to(blobs / "w")  # HF snapshots link into blobs/
    (snap / "tokenizer.json").symlink_to(blobs / "t")
    return snap


def test_model_fingerprint_hashes_the_loaded_snapshot_only(tmp_path: Path) -> None:
    root = tmp_path / "models"
    blobs = root / "models--x" / "blobs"
    blobs.mkdir(parents=True)
    (blobs / "w").write_bytes(b"weights")
    (blobs / "t").write_bytes(b"tokens")
    snap = _snapshot(root, "rev1", blobs)
    first = benchmark.model_fingerprint(snap, root)
    # Cache bookkeeping, other revisions and other models are not what the model loaded.
    (root / "models--x" / "files_metadata.json").write_text('{"downloaded_at": 1}')
    (root / ".locks").mkdir()
    old = root / "models--x" / "snapshots" / "rev0"
    old.mkdir()
    (old / "model.onnx").write_bytes(b"old weights")
    (root / "models--y" / "snapshots" / "r").mkdir(parents=True)
    (root / "models--y" / "snapshots" / "r" / "model.onnx").write_bytes(b"other model")
    assert benchmark.model_fingerprint(snap, root) == first
    # Paths are relative to the snapshot: the same bytes under a new revision hash the same.
    assert benchmark.model_fingerprint(_snapshot(root, "rev2", blobs), root) == first
    # A nested file is hashed, through its link.
    (blobs / "w").write_bytes(b"weights2")
    assert benchmark.model_fingerprint(snap, root) != first
    (blobs / "w").write_bytes(b"weights")
    (snap / "onnx" / "extra.bin").write_bytes(b"x")
    assert benchmark.model_fingerprint(snap, root) != first
    (snap / "onnx" / "extra.bin").unlink()
    # A linked directory or a dangling link would be skipped by the walk: refuse both.
    (blobs / "sub").mkdir()
    (snap / "linked").symlink_to(blobs / "sub")
    with pytest.raises(RuntimeError, match="not a regular file"):
        benchmark.model_fingerprint(snap, root)
    (snap / "linked").unlink()
    (snap / "dangling.json").symlink_to(blobs / "missing")
    with pytest.raises(RuntimeError, match="not a regular file"):
        benchmark.model_fingerprint(snap, root)


def test_model_fingerprint_fails_clearly(tmp_path: Path) -> None:
    root = tmp_path / "models"
    with pytest.raises(RuntimeError, match="not a directory"):
        benchmark.model_fingerprint(root / "missing", root)
    (root / "empty").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="no files"):
        benchmark.model_fingerprint(root / "empty", root)
    outside = tmp_path / "outside.onnx"
    outside.write_bytes(b"x")
    (root / "empty" / "model.onnx").symlink_to(outside)
    with pytest.raises(RuntimeError, match="outside the model cache"):
        benchmark.model_fingerprint(root / "empty", root)


def test_model_fingerprint_uses_the_snapshot_the_model_loaded() -> None:
    snap = embeddings.model_dir()
    # Resolved on both sides: the model cache may itself be a link.
    assert snap.resolve().is_relative_to(get_settings().models_dir.resolve())
    assert snap.parent.name == "snapshots"
    assert snap.name == (snap.parent.parent / "refs" / "main").read_text().strip()


def test_versions_come_from_the_running_environment() -> None:
    v = benchmark.versions()
    assert {"fastembed", "numpy", "onnxruntime", "pypdf", "tokenizers"} <= set(benchmark.VERSIONED)
    assert set(v) == {"python", *benchmark.VERSIONED}
    assert v["python"] == platform.python_version()
    assert all(v[p] == importlib.metadata.version(p) for p in benchmark.VERSIONED)


def test_dataset_shape() -> None:
    counts = {cat: sum(c.category == cat for c in CASES) for cat in benchmark.CATEGORIES}
    assert len(CASES) >= 150 and all(n >= 10 for n in counts.values()), counts
    assert {c.language for c in CASES} == set(benchmark.LANGUAGES)
    assert {c.tenant for c in CASES} == set(benchmark.TENANTS)


# --- metrics on small known examples ----------------------------------------------------


def test_doc_metrics_on_empty_short_and_duplicate_results() -> None:
    assert recall_at_k([], ["a"], 5) == 0.0
    assert precision_at_k([], ["a"], 5) == 0.0
    assert mrr([], ["a"], 5) == 0.0
    # Fewer than k results: precision divides by what was returned.
    assert precision_at_k(["a", "x"], ["a"], 5) == 0.5
    # Duplicates: recall counts a document once; precision counts every chunk from it.
    assert recall_at_k(["a", "a", "x"], ["a", "b"], 3) == 0.5
    assert precision_at_k(["a", "a", "x"], ["a", "b"], 3) == pytest.approx(2 / 3)
    assert mrr(["x", "b", "a"], ["a", "b"], 3) == 0.5


def test_ndcg_is_graded_and_ignores_repeats() -> None:
    grades = {"a": 2, "b": 1}
    assert ndcg_at_k(["a", "b"], grades, 5) == pytest.approx(1.0)
    assert ndcg_at_k([], grades, 5) == 0.0
    assert ndcg_at_k(["x"], {}, 5) == 0.0
    # b first then a: (1/log2 2 + 3/log2 3) / (3/log2 2 + 1/log2 3)
    expected = (1 + 3 / np.log2(3)) / (3 + 1 / np.log2(3))
    assert ndcg_at_k(["b", "a"], grades, 5) == pytest.approx(expected)
    # A repeated document gains only once, so repeats cannot push nDCG above 1.
    assert ndcg_at_k(["a", "a", "a"], {"a": 2}, 3) == pytest.approx(1.0)
    assert ndcg_at_k(["x", "a"], {"a": 2}, 1) == 0.0


def test_chance_recall_is_what_a_random_ranking_scores() -> None:
    assert chance_recall_at_k([1], 4, 1) == pytest.approx(0.25)
    assert chance_recall_at_k([1], 4, 4) == pytest.approx(1.0)
    assert chance_recall_at_k([1], 4, 10) == pytest.approx(1.0)  # k beyond the pool
    assert chance_recall_at_k([2], 4, 1) == pytest.approx(0.5)
    # Mean over relevant documents: (1 - C(3,2)/C(4,2)) and (1 - C(2,2)/C(4,2)).
    assert chance_recall_at_k([1, 2], 4, 2) == pytest.approx((0.5 + 5 / 6) / 2)
    assert chance_recall_at_k([], 4, 2) == 0.0


def test_rank_filters_and_breaks_ties_by_corpus_order() -> None:
    scores = np.array([0.5, 0.9, 0.9, 0.7, 0.9], dtype=np.float32)
    visible = np.array([True, True, True, True, False])
    assert benchmark.rank(scores, visible, 3) == [1, 2, 3]
    assert benchmark.rank(scores, visible, 10) == [1, 2, 3, 0]
    assert benchmark.rank(scores, np.zeros(5, dtype=bool), 3) == []


def test_case_scoring_by_hand() -> None:
    case = benchmark.Case(
        id="v2-ex-999",
        category="exact_match",
        language="en",
        tenant="bricklore",
        query="q",
        relevant=(benchmark.Label("d1", 2, "fact one"), benchmark.Label("d2", 1, "fact two")),
        hard_negatives=("d3",),
        excluded=(),
        note="n",
    )
    hits = [
        benchmark.Hit("d3", None, "nothing", 0.8),
        benchmark.Hit("d1", None, "has Fact One here", 0.7),
        benchmark.Hit("d1", None, "again", 0.6),
    ]
    m = benchmark.score_case(case, hits, threshold=0.75)["metrics"]
    assert m["doc_recall@1"] == 0.0 and m["doc_recall@3"] == 0.5
    assert m["evidence_recall@3"] == 0.5
    assert m["mrr@10"] == 0.5
    assert m["hard_negative_outranks"] is True
    assert m["ndcg@5"] == pytest.approx((3 / np.log2(3)) / (3 + 1 / np.log2(3)), abs=1e-4)
    assert m["chunk_precision@5"] == pytest.approx(2 / 3, abs=1e-4)
    assert m["doc_precision@5"] == 0.5  # distinct documents d3 and d1; d1 is relevant
    # The best hit is the lure: the app sees 0.8, but no relevant chunk clears 0.75.
    assert m["best_score"] == 0.8 and m["relevant_best_score"] == 0.7
    assert m["grounded"] is False
    assert m["kept_doc_recall@5"] == 0.0
    # The same evidence in another document's chunk does not count.
    other = [benchmark.Hit("d3", None, "fact one", 0.9)]
    assert benchmark.score_case(case, other, threshold=0.5)["metrics"]["evidence_recall@1"] == 0.0


def test_no_answer_scoring() -> None:
    case = benchmark.Case("v2-na-999", "no_answer", "en", "bricklore", "q", (), (), (), "n")
    low = benchmark.score_case(case, [benchmark.Hit("d1", None, "t", 0.4)], threshold=0.6)
    assert low["metrics"] == {"best_score": 0.4, "false_positive": False, "lure_top1": None}
    empty = benchmark.score_case(case, [], threshold=0.6)
    assert empty["metrics"] == {"best_score": 0.0, "false_positive": False, "lure_top1": None}
    # The raw score is compared, not the rounded one: 0.59996 rounds to 0.6 but stays below.
    edge = benchmark.score_case(case, [benchmark.Hit("d1", None, "t", 0.59996)], threshold=0.6)
    assert edge["metrics"]["false_positive"] is False
    lured = benchmark.Case("v2-na-998", "no_answer", "en", "bricklore", "q", (), ("d1",), (), "n")
    hit = [benchmark.Hit("d1", None, "t", 0.7)]
    assert benchmark.score_case(lured, hit, threshold=0.6)["metrics"]["lure_top1"] is True


def test_summaries_keep_metric_families_apart() -> None:
    pos = {
        "doc_recall@1": 1.0,
        "doc_recall@5": 1.0,
        "best_score": 0.7,
        "relevant_best_score": 0.7,
        "grounded": True,
        "hard_negative_outranks": None,
    }
    neg = {"best_score": 0.65, "false_positive": True, "lure_top1": None}
    rows = [
        {"category": "exact_match", "known_tokens": 3, "pool_chunks": 8, "metrics": pos},
        {"category": "no_answer", "known_tokens": 2, "pool_chunks": 8, "metrics": neg},
        {
            "category": "metadata",
            "known_tokens": 2,
            "pool_chunks": 8,
            "metrics": neg | {"false_positive": False},
        },
        # Unreadable rows (only [UNK]) are counted apart and kept out of every other family.
        {"category": "thai", "known_tokens": 0, "query_tokens": ["[UNK]"], "metrics": pos},
        {"category": "no_answer", "known_tokens": 0, "query_tokens": ["[UNK]"], "metrics": neg},
    ]
    s = benchmark.summarize(rows)
    assert s["positives"]["cases"] == 1 and s["positives"]["doc_recall@1"] == 1.0
    assert s["positives"]["found@5"] == 1 and s["positives"]["missed@5"] == 0
    assert s["positives"]["min_pool_chunks"] == 8 and s["positives"]["small_pool"] is True
    assert s["no_answer"] == {
        "cases": 1,
        "false_positives": 1,
        "false_positive_rate": 1.0,
        "accuracy": 0.0,
        "mean_best_score": 0.65,
        "lure_top1_rate": None,
    }
    assert s["hidden_answer"]["cases"] == 1
    assert s["hidden_answer"]["false_positive_rate"] == 0.0
    assert s["hard_negatives"] == {"cases": 0, "outranked_rate": None}
    unreadable = s["unreadable_queries"]
    assert {k: unreadable[k] for k in ("cases", "answerable", "unanswerable")} == {
        "cases": 2,
        "answerable": 1,
        "unanswerable": 1,
    }
    assert unreadable["distinct_encodings"] == 1
    assert unreadable["positives"]["cases"] == 1
    # An unreadable no-answer query that is answered is a false positive, reported, not dropped.
    # Whole-dict compare: a dropped family fails as an assertion, not as a TypeError on None.
    assert unreadable["no_answer"] == {
        "cases": 1,
        "false_positives": 1,
        "false_positive_rate": 1.0,
        "accuracy": 0.0,
        "mean_best_score": 0.65,
        "lure_top1_rate": None,
    }, "unreadable no_answer"
    # all_cases pools readable and unreadable rows, under its own label.
    every = s["all_cases"]
    assert every["cases"] == 5
    assert every["positives"]["cases"] == 2
    assert every["no_answer"]["cases"] == 2 and every["no_answer"]["false_positives"] == 2
    assert every["hidden_answer"]["cases"] == 1


# --- the benchmark run ------------------------------------------------------------------


POSITIVE = benchmark.Case(
    "v2-ex-998",
    "exact_match",
    "en",
    "bricklore",
    "q",
    (benchmark.Label("d1", 2, "fact"),),
    (),
    (),
    "n",
)
ABSENT = benchmark.Case("v2-na-997", "no_answer", "en", "bricklore", "q", (), (), (), "n")


@pytest.mark.parametrize(
    ("score", "kept"),
    [(0.6, True), (math.nextafter(0.6, 0.0), False), (math.nextafter(0.6, 1.0), True)],
    ids=["equal", "just-below", "just-above"],
)
def test_threshold_boundary_matches_search_knowledge(
    score: float, kept: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A chunk scoring exactly the threshold is kept (>=), as search_knowledge keeps it."""
    hit = [benchmark.Hit("d1", None, "fact", score)]
    m = benchmark.score_case(POSITIVE, hit, threshold=0.6)["metrics"]
    assert m["grounded"] is kept and m["kept_doc_recall@5"] == float(kept), (
        "grounded at the boundary"
    )
    assert benchmark.score_case(ABSENT, hit, threshold=0.6)["metrics"]["false_positive"] is kept
    row = benchmark.threshold_sweep([score], [score], [0.6])[0]
    assert row["positive_grounded"] == float(kept) and row["negative_rejected"] == float(not kept)

    async def fake_retrieve(*_: object) -> list[Retrieved]:
        return [Retrieved(uuid.uuid4(), uuid.uuid4(), "DOC-01", None, "d1", "fact", score)]

    monkeypatch.setattr(knowledge, "retrieve", fake_retrieve)
    settings = get_settings().model_copy(update={"similarity_threshold": 0.6})
    found = anyio.run(knowledge.search_knowledge, None, uuid.uuid4(), "q", settings)
    assert (not found.insufficient) is kept


def test_threshold_inputs_are_raw_scores() -> None:
    """0.59996 is shown as 0.6 but stays below a 0.6 threshold everywhere, the sweep included."""
    hit = [benchmark.Hit("d1", None, "fact", 0.59996)]
    assert benchmark.best_scores(POSITIVE, hit) == (0.59996, 0.59996)
    assert benchmark.best_scores(ABSENT, []) == (0.0, 0.0)
    assert benchmark.score_case(POSITIVE, hit, 0.6)["metrics"]["relevant_best_score"] == 0.6
    assert benchmark.score_case(POSITIVE, hit, 0.6)["metrics"]["grounded"] is False
    assert benchmark.threshold_sweep([0.59996], [], [0.6])[0]["positive_grounded"] == 0.0


def test_empty_and_small_retrieval_pools() -> None:
    nothing = benchmark.score_case(POSITIVE, [], threshold=0.6)["metrics"]
    assert all(nothing[f"doc_recall@{k}"] == 0.0 for k in benchmark.KS)
    assert nothing["mrr@10"] == 0.0 and nothing["ndcg@10"] == 0.0
    assert nothing["chunk_precision@5"] == 0.0 and nothing["grounded"] is False
    one = benchmark.score_case(POSITIVE, [benchmark.Hit("d1", None, "fact", 0.7)], 0.6)["metrics"]
    assert one["doc_recall@1"] == 1.0 and one["chunk_precision@5"] == 1.0  # 1 of 1 returned
    # A pool smaller than the depth returns only what is visible.
    scores = np.array([0.2, 0.9], dtype=np.float32)
    assert benchmark.rank(scores, np.array([True, False]), benchmark.DEPTH) == [0]


def test_chance_baseline_uses_the_case_tenants_visible_pool() -> None:
    case = benchmark.Case(
        "v2-md-998",
        "multi_doc",
        "en",
        "bricklore",
        "q",
        (benchmark.Label("d1", 2, "a"), benchmark.Label("d2", 1, "b")),
        (),
        (),
        "n",
    )
    pool = {"d1": 2, "d2": 1, "x": 5}  # 8 visible chunks
    # recall@k of d1 = 1 - C(6,k)/C(8,k); of d2 = 1 - C(7,k)/C(8,k); the mean over both.
    assert benchmark.chance_metrics(case, pool) == {
        "chance_doc_recall@1": 0.1875,  # (2/8 + 1/8) / 2
        "chance_doc_recall@3": 0.5089,  # (1 - 20/56 + 1 - 35/56) / 2
        "chance_doc_recall@5": 0.7589,  # (1 - 6/56 + 1 - 21/56) / 2
        "chance_doc_recall@10": 1.0,  # k beyond the pool of 8
    }
    # A relevant document with no visible chunk, or an empty pool, has no chance at all.
    assert benchmark.chance_metrics(case, {})["chance_doc_recall@10"] == 0.0
    assert benchmark.chance_metrics(case, {"d1": 1})["chance_doc_recall@1"] == 0.5  # (1 + 0) / 2


def _positive_row(category: str, language: str, tenant: str, recall: float) -> dict[str, object]:
    metrics = {
        "doc_recall@1": recall,
        "doc_recall@5": recall,
        "best_score": 0.7,
        "relevant_best_score": 0.7,
        "grounded": True,
        "hard_negative_outranks": None,
    }
    return {
        "category": category,
        "language": language,
        "tenant": tenant,
        "known_tokens": 1,
        "metrics": metrics,
    }


def test_groups_split_rows_by_category_language_and_tenant() -> None:
    rows = [
        _positive_row("exact_match", "en", "bricklore", 1.0),
        _positive_row("semantic", "th", "kanok", 0.0),
        _positive_row("semantic", "en", "kanok", 0.5),
    ]
    g = benchmark.groups(rows)
    assert list(g) == ["by_category", "by_language", "by_tenant"]
    assert list(g["by_category"]) == ["exact_match", "semantic"]
    assert g["by_category"]["semantic"]["positives"]["cases"] == 2, "by_category.semantic"
    assert g["by_category"]["semantic"]["positives"]["doc_recall@1"] == 0.25
    assert g["by_language"]["en"]["positives"]["doc_recall@1"] == 0.75
    assert g["by_language"]["th"]["positives"]["doc_recall@1"] == 0.0
    assert g["by_tenant"]["kanok"]["positives"]["cases"] == 2
    assert g["by_tenant"]["bricklore"]["positives"]["doc_recall@1"] == 1.0


def test_benchmark_is_reproducible_and_isolated() -> None:
    s = get_settings()
    first = benchmark.run(s.chunk_tokens, s.chunk_overlap, s.similarity_threshold)
    second = benchmark.run(s.chunk_tokens, s.chunk_overlap, s.similarity_threshold)
    assert benchmark.result_text(first) == benchmark.result_text(second)
    iso = first["summary"]["isolation"]
    assert iso["filtered_foreign_hits"] == 0
    assert iso["unfiltered_foreign_cases"] > 0  # the filter has work to do in this corpus
    assert len(first["cases"]) == len(CASES)
    families = ("positives", "no_answer", "hidden_answer", "unreadable_queries")
    assert sum(first["summary"][f]["cases"] for f in families) == len(CASES)
    assert first["summary"]["all_cases"]["cases"] == len(CASES)
    pos = first["summary"]["positives"]
    assert all(0 < pos[f"chance_doc_recall@{k}"] <= 1 for k in benchmark.KS)


def vars_of(label: benchmark.Label) -> dict[str, object]:
    return {"doc": label.doc, "grade": label.grade}


def _committed(size: int, overlap: int) -> dict[str, object]:
    result: dict[str, object] = json.loads(benchmark.result_path(size, overlap).read_text())
    return result


@pytest.mark.parametrize(("size", "overlap"), CONFIGS)
def test_committed_result_matches_this_benchmark(size: int, overlap: int) -> None:
    """Every platform: a committed result whose inputs, code, model or settings went stale fails."""
    s = get_settings()
    committed = _committed(size, overlap)
    assert committed["dataset"] == {
        "name": benchmark.NAME,
        "version": benchmark.version(),
        "sha256": benchmark.checksum(),
        "cases": len(CASES),
        "documents": len(DOCS),
    }
    config = dict(committed["config"])  # type: ignore[call-overload]
    versions, here = config.pop("versions"), benchmark.versions()
    assert config == {
        "chunk_size": size,
        "overlap": overlap,
        "threshold": s.similarity_threshold,
        "depth": benchmark.DEPTH,
        "top_k": s.top_k,
        "sweep": SWEEP,
        "chunks": len(benchmark.benchmark_index(size, overlap).index.chunks),
        "embedding_model": s.embedding_model,
        "code_sha256": benchmark.code_fingerprint(),
        "model_sha256": benchmark.model_fingerprint(embeddings.model_dir(), s.models_dir),
        "platform": benchmark.RESULTS_PLATFORM,
    }
    assert benchmark.TOP_K == s.top_k
    # uv.lock pins the libraries; .python-version pins 3.12 only, so the patch release is
    # compared by the strict test on the results platform.
    assert {k: v for k, v in versions.items() if k != "python"} == {
        k: v for k, v in here.items() if k != "python"
    }
    assert versions["python"].rsplit(".", 1)[0] == here["python"].rsplit(".", 1)[0]


@pytest.mark.parametrize(("size", "overlap"), CONFIGS)
def test_committed_summaries_reconcile_with_their_cases(size: int, overlap: int) -> None:
    """Every platform: each summary is what its own case rows add up to. The sweep and the
    isolation counters need raw scores, so the strict test checks those."""
    committed = _committed(size, overlap)
    cases: list[dict[str, object]] = committed["cases"]  # type: ignore[assignment]
    summary: dict[str, object] = committed["summary"]  # type: ignore[assignment]
    assert {k: v for k, v in summary.items() if k not in ("isolation", "threshold_sweep")} == (
        benchmark.summarize(cases)
    )
    groups = {k: committed[k] for k in ("by_category", "by_language", "by_tenant")}
    assert groups == benchmark.groups(cases)
    # Each row is this dataset's case, with this tokenizer's tokens.
    assert [
        (c["case_id"], c["category"], c["language"], c["tenant"], c["query"], c["expected"])
        for c in cases
    ] == [
        (c.id, c.category, c.language, c.tenant, c.query, [vars_of(x) for x in c.relevant])
        for c in CASES
    ]
    assert [c["query_tokens"] for c in cases] == [embeddings.query_tokens(c.query) for c in CASES]
    # Each row's doc metrics follow from its own ranking.
    for c in cases:
        expected, metrics = c["expected"], c["metrics"]
        ranked = [h["doc"] for h in c["retrieved"]]
        if expected:
            relevant = [e["doc"] for e in expected]
            for k in benchmark.KS:
                recall = round(recall_at_k(ranked, relevant, k), 4)
                assert metrics[f"doc_recall@{k}"] == recall, (c["case_id"], f"doc_recall@{k}")
        assert metrics["best_score"] == (c["retrieved"][0]["score"] if ranked else 0.0)
    # The sweep row at the run's threshold agrees with the readable families.
    threshold = committed["config"]["threshold"]  # type: ignore[index]
    row = next(r for r in summary["threshold_sweep"] if r["threshold"] == threshold)  # type: ignore[attr-defined]
    pos, absent = summary["positives"], (summary["no_answer"], summary["hidden_answer"])
    assert row["positive_grounded"] == pos["grounded_rate"]  # type: ignore[index]
    negatives = sum(f["cases"] for f in absent)  # type: ignore[index]
    rejected = 1 - sum(f["false_positives"] for f in absent) / negatives  # type: ignore[index]
    assert row["negative_rejected"] == round(rejected, 4)
    assert summary["isolation"]["filtered_foreign_hits"] == 0  # type: ignore[index]


@pytest.mark.skipif(
    benchmark.platform_tag() != benchmark.RESULTS_PLATFORM,
    reason=f"committed scores come from {benchmark.RESULTS_PLATFORM} (the devagent-gates image);"
    " the quantized model scores differ slightly elsewhere, so the strict check runs there only",
)
@pytest.mark.parametrize(("size", "overlap"), CONFIGS)
def test_committed_scores_reproduce_exactly(size: int, overlap: int) -> None:
    fresh = benchmark.run(size, overlap, get_settings().similarity_threshold)
    committed = benchmark.result_path(size, overlap).read_text()
    assert benchmark.result_text(fresh) == committed, f"{size}/{overlap}: committed file differs"


@pytest.mark.anyio
async def test_in_memory_benchmark_matches_db_retrieval(
    db: AsyncSession, org_a: User, org_b: User
) -> None:
    """The masked in-memory search returns what rag.retrieve returns for the same tenant."""
    s = get_settings()
    orgs = {"bricklore": org_a, "kanok": org_b}
    for doc in DOCS.values():
        user = orgs[doc.tenant]
        filename, data = benchmark.doc_file(doc)
        uploaded = await documents.upload(db, user.organization_id, user.id, filename, data, s)
        if doc.status != "READY":
            await db.execute(
                update(Document).where(Document.id == uploaded.id).values(status=doc.status)
            )
            await db.commit()
    index = benchmark.benchmark_index(s.chunk_tokens, s.chunk_overlap)
    for case in CASES:
        user = orgs[case.tenant]
        from_db = await retrieve(db, user.organization_id, case.query, benchmark.DEPTH)
        hits = index.search(case.tenant, case.query, benchmark.DEPTH)
        assert [h.text for h in hits] == [r.text for r in from_db], case.id
        assert [h.score for h in hits] == pytest.approx([r.score for r in from_db], abs=1e-4)
