"""Retrieval dataset v2: label validation, metric maths, determinism and the DB pin."""

import json
import re
import shutil
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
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
from app.modules.rag.retrieve import retrieve

CASES = benchmark.load_cases()
DOCS = benchmark.load_manifest()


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


def test_model_fingerprint_covers_model_files_not_cache_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = tmp_path / "models--x" / "snapshots" / "rev"
    snap.mkdir(parents=True)
    (snap / "model.onnx").write_bytes(b"weights")
    meta = tmp_path / "models--x" / "files_metadata.json"
    meta.write_text("{}")
    monkeypatch.setattr(benchmark, "get_settings", lambda: type("S", (), {"models_dir": tmp_path}))
    first = benchmark.fingerprint()["model_sha256"]
    meta.write_text('{"downloaded_at": 1}')  # cache bookkeeping differs between downloads
    (tmp_path / ".locks").mkdir()
    (tmp_path / ".locks" / "a.lock").write_text("")
    assert benchmark.fingerprint()["model_sha256"] == first
    (snap / "model.onnx").write_bytes(b"weights2")
    assert benchmark.fingerprint()["model_sha256"] != first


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
    assert s["positives"]["min_pool_chunks"] == 8 and s["positives"]["small_pool"] is True
    assert s["no_answer"] == {
        "cases": 1,
        "false_positive_rate": 1.0,
        "accuracy": 0.0,
        "mean_best_score": 0.65,
        "lure_top1_rate": None,
    }
    assert s["hidden_answer"]["cases"] == 1
    assert s["hidden_answer"]["false_positive_rate"] == 0.0
    assert s["hard_negatives"] == {"cases": 0, "outranked_rate": None}
    assert s["unreadable_queries"] == {"cases": 2, "distinct_encodings": 1}


# --- the benchmark run ------------------------------------------------------------------


def test_benchmark_is_reproducible_and_isolated() -> None:
    s = get_settings()
    first = benchmark.run(s.chunk_tokens, s.chunk_overlap, s.similarity_threshold)
    second = benchmark.run(s.chunk_tokens, s.chunk_overlap, s.similarity_threshold)
    assert json.dumps(first) == json.dumps(second)
    assert first["dataset"]["version"] == benchmark.version()
    iso = first["summary"]["isolation"]
    assert iso["filtered_foreign_hits"] == 0
    assert iso["unfiltered_foreign_cases"] > 0  # the filter has work to do in this corpus
    assert len(first["cases"]) == len(CASES)
    families = ("positives", "no_answer", "hidden_answer", "unreadable_queries")
    assert sum(first["summary"][f]["cases"] for f in families) == len(CASES)
    pos = first["summary"]["positives"]
    assert all(0 < pos[f"chance_doc_recall@{k}"] <= 1 for k in benchmark.KS)
    # The committed result was written by another process. The quantized ONNX model embeds
    # slightly differently per platform (macOS arm64 vs Linux aarch64: ~1e-4), which flips
    # near-tied ranks, so scores and metrics are compared only on the result's own platform.
    committed = json.loads(
        (benchmark.EVALS_DIR / "results" / "retrieval-v2-c400-o60.json").read_text()
    )
    committed["config"].pop("embedding_model")
    assert first["config"]["platform"] == benchmark.platform_tag()
    assert committed["dataset"] == first["dataset"]
    same = ("platform", "code_sha256", "model_sha256", "chunks", "chunk_size", "overlap")
    assert {k: committed["config"][k] for k in same if k != "platform"} == {
        k: first["config"][k] for k in same if k != "platform"
    }
    labels = ("case_id", "category", "language", "tenant", "query", "expected", "query_tokens")
    assert [{k: c[k] for k in labels} for c in committed["cases"]] == [
        {k: c[k] for k in labels} for c in first["cases"]
    ]
    if committed["config"]["platform"] == first["config"]["platform"]:
        assert committed == first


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
