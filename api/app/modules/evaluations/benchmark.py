"""Retrieval dataset v2: a CLI-only benchmark over a frozen two-tenant corpus (`evals/corpus/v2`).

Not wired to the API or the eval runs table. It uses the production extract -> normalise -> chunk
-> embed code (CorpusIndex) and the same filters as `rag.retrieve`: the case's tenant and READY
documents only. `tests/test_retrieval_benchmark.py` pins the search to the pgvector path.
"""

import hashlib
import importlib.metadata
import json
import platform
import statistics
import unicodedata
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from app.cli.pdf import text_pdf
from app.cli.seed import PAGE_BREAK
from app.core.config import get_settings
from app.infrastructure.embeddings import embed_query, model_dir, query_tokens
from app.modules.evaluations.corpus import CorpusIndex, Hit
from app.modules.evaluations.metrics import (
    chance_recall_at_k,
    mrr,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    threshold_sweep,
)
from app.modules.evaluations.runner import EVALS_DIR, SWEEP
from app.modules.ingestion.extract import Page, extract
from app.modules.ingestion.normalize import normalize

NAME = "helix-retrieval-v2"
CORPUS_DIR = EVALS_DIR / "corpus" / "v2"
MANIFEST_PATH = CORPUS_DIR / "manifest.json"
DATASET_PATH = EVALS_DIR / "datasets" / "retrieval-v2.jsonl"
CATEGORIES = (
    "exact_match",
    "semantic",
    "paraphrase",
    "multi_doc",
    "disambiguation",
    "metadata",
    "hard_negative",
    "thai",
    "boundary",
    "no_answer",
)
LANGUAGES = ("en", "th", "mixed")
TENANTS = ("bricklore", "kanok")
KS = (1, 3, 5, 10)
DEPTH = max(KS)  # chunks retrieved per case; every @k metric is a prefix of this ranking
TOP_K = 5  # the app's default top_k: precision and kept recall use it
# Committed results are written, and strictly compared, in the devagent-gates image.
RESULTS_PLATFORM = "Linux-aarch64"
APP_DIR = Path(__file__).resolve().parents[2]
# Every app module the benchmark imports, relative to APP_DIR, hashed in this (sorted) order.
CODE_FILES = (
    "cli/pdf.py",
    "cli/seed.py",
    "core/config.py",
    "infrastructure/embeddings.py",
    "modules/evaluations/benchmark.py",
    "modules/evaluations/corpus.py",
    "modules/evaluations/metrics.py",
    "modules/evaluations/runner.py",
    "modules/ingestion/chunk.py",
    "modules/ingestion/extract.py",
    "modules/ingestion/normalize.py",
)
# Libraries whose code computes a score: PDF text, tokens, the ONNX model and the maths.
VERSIONED = ("fastembed", "numpy", "onnxruntime", "pypdf", "tokenizers")


@dataclass(frozen=True, slots=True)
class Doc:
    id: str
    tenant: str
    file: str  # relative to CORPUS_DIR; *.pdf.txt sources are rendered to PDF like the demo docs
    status: str  # only READY documents are searchable, as in rag.retrieve
    language: str


@dataclass(frozen=True, slots=True)
class Label:
    doc: str
    grade: int  # 2 answers the query, 1 supports it
    evidence: str  # a passage of the document; a chunk holding it is a relevant chunk


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    category: str
    language: str
    tenant: str
    query: str
    relevant: tuple[Label, ...]
    hard_negatives: tuple[str, ...]  # same tenant, READY, lexically close, without the answer
    excluded: tuple[Label, ...]  # answer-bearing documents the case must not see
    note: str


@cache
def load_manifest() -> dict[str, Doc]:
    rows = json.loads(MANIFEST_PATH.read_text())["documents"]
    return {r["id"]: Doc(**r) for r in rows}


def _labels(rows: list[dict[str, Any]]) -> tuple[Label, ...]:
    return tuple(Label(r["doc"], r.get("grade", 0), r["evidence"]) for r in rows)


@cache
def load_cases() -> list[Case]:
    cases = []
    for line in DATASET_PATH.read_text().splitlines():
        r = json.loads(line)
        cases.append(
            Case(
                r["id"],
                r["category"],
                r["language"],
                r["tenant"],
                r["query"],
                _labels(r["relevant"]),
                tuple(r["hard_negatives"]),
                _labels(r["excluded"]),
                r["note"],
            )
        )
    return cases


def doc_file(doc: Doc) -> tuple[str, bytes]:
    """(filename, bytes) as an upload would send it."""
    path = CORPUS_DIR / doc.file
    source = path.read_text()
    if path.name.endswith(".pdf.txt"):
        return path.name.removesuffix(".txt"), text_pdf(source.split(PAGE_BREAK))
    return path.name, source.encode()


@cache
def doc_pages(doc_id: str) -> list[Page]:
    name, data = doc_file(load_manifest()[doc_id])
    return normalize(extract(data, "application/pdf" if name.endswith(".pdf") else "text/plain"))


def doc_text(doc_id: str) -> str:
    return "\n\n".join(p.text for p in doc_pages(doc_id))


def contains(text: str, evidence: str) -> bool:
    """Case-insensitive, after the NFKC that ingestion applies (it splits Thai SARA AM)."""
    return unicodedata.normalize("NFKC", evidence).casefold() in text.casefold()


def checksum_inputs() -> dict[str, Path]:
    files = {"retrieval-v2.jsonl": DATASET_PATH, "manifest.json": MANIFEST_PATH}
    return files | {d.file: CORPUS_DIR / d.file for d in load_manifest().values()}


def checksum() -> str:
    """sha256 over each input's name and bytes, so a corpus edit changes the version too."""
    h = hashlib.sha256()
    for name, path in checksum_inputs().items():
        data = path.read_bytes()
        h.update(f"{name}\0{len(data)}\0".encode())
        h.update(data)
    return h.hexdigest()


def version() -> str:
    return f"2-{checksum()[:8]}"


def code_fingerprint(app_dir: Path = APP_DIR) -> str:
    """sha256 over each CODE_FILES path and its bytes, in CODE_FILES order."""
    h = hashlib.sha256()
    for rel in CODE_FILES:
        h.update(rel.encode() + b"\0" + (app_dir / rel).read_bytes())
    return h.hexdigest()


def model_fingerprint(snapshot: Path, root: Path) -> str:
    """sha256 over every file of the loaded snapshot, recursively, by path relative to it.

    Links are followed (HF snapshots link into blobs/) but must stay inside the model cache
    `root`. Cache bookkeeping, other revisions and other models are outside the snapshot."""
    if not snapshot.is_dir():
        raise RuntimeError(f"model snapshot {snapshot} is not a directory")
    cache_root = root.resolve()
    entries = list(snapshot.rglob("*"))  # rglob does not enter linked directories
    for path in entries:
        if path.is_symlink() and not path.is_file():
            raise RuntimeError(f"{path} is a link but not a regular file (directory or dangling)")
    files = sorted((p for p in entries if p.is_file()), key=lambda p: p.as_posix())
    if not files:
        raise RuntimeError(f"model snapshot {snapshot} has no files")
    h = hashlib.sha256()
    for path in files:
        if not path.resolve().is_relative_to(cache_root):
            raise RuntimeError(f"{path} links outside the model cache {root}")
        h.update(path.relative_to(snapshot).as_posix().encode() + b"\0" + path.read_bytes())
    return h.hexdigest()


def fingerprint() -> dict[str, str]:
    """What the dataset checksum does not cover but the numbers depend on: code and model."""
    return {
        "code_sha256": code_fingerprint(),
        "model_sha256": model_fingerprint(model_dir(), get_settings().models_dir),
    }


def versions() -> dict[str, str]:
    """Installed versions of the running environment, read at run time."""
    return {"python": platform.python_version()} | {
        name: importlib.metadata.version(name) for name in VERSIONED
    }


def platform_tag() -> str:
    """OS and CPU: the quantized model's scores differ slightly between platforms."""
    return f"{platform.system()}-{platform.machine()}"


def rank(scores: np.ndarray, visible: np.ndarray, depth: int) -> list[int]:
    """Indexes of the best `depth` visible scores; ties keep corpus order (stable sort)."""
    order = np.argsort(-scores, kind="stable")
    return [int(i) for i in order if visible[i]][:depth]


class BenchmarkIndex:
    def __init__(self, size: int, overlap: int) -> None:
        docs = load_manifest()
        self.index = CorpusIndex(size, overlap, [(d, doc_pages(d)) for d in docs])
        owners = [docs[name] for name, _, _ in self.index.chunks]
        self.tenant = np.array([d.tenant for d in owners])
        self.ready = np.array([d.status == "READY" for d in owners])

    def visible_chunks(self, tenant: str) -> dict[str, int]:
        """Searchable chunks per document for one tenant."""
        mask = (self.tenant == tenant) & self.ready
        counts: dict[str, int] = {}
        for (name, _, _), visible in zip(self.index.chunks, mask, strict=True):
            if visible:
                counts[name] = counts.get(name, 0) + 1
        return counts

    def search(self, tenant: str, query: str, k: int, *, filtered: bool = True) -> list[Hit]:
        """`filtered=False` drops the tenant and READY filter, only to show what it prevents."""
        scores = self.index.matrix @ np.asarray(embed_query(query), dtype=np.float32)
        mask = (self.tenant == tenant) & self.ready if filtered else np.ones(len(scores), bool)
        hits = []
        for i in rank(scores, mask, k):
            name, page, text = self.index.chunks[i]
            hits.append(Hit(name, page, text, float(scores[i])))
        return hits


@lru_cache(maxsize=4)
def benchmark_index(size: int, overlap: int) -> BenchmarkIndex:
    return BenchmarkIndex(size, overlap)


def _hard_negative_outranks(ranked: list[str], case: Case) -> bool | None:
    """True when a hard negative appears before the first relevant document (or alone)."""
    if not case.hard_negatives:
        return None
    relevant = {label.doc for label in case.relevant}
    first_relevant = next((i for i, d in enumerate(ranked) if d in relevant), len(ranked))
    first_negative = next((i for i, d in enumerate(ranked) if d in case.hard_negatives), None)
    return first_negative is not None and first_negative < first_relevant


def best_scores(case: Case, hits: list[Hit]) -> tuple[float, float]:
    """Raw (unrounded) best score, and best relevant score within the app's top_k."""
    relevant = {label.doc for label in case.relevant}
    best = hits[0].score if hits else 0.0
    relevant_best = max((h.score for h in hits[:TOP_K] if h.filename in relevant), default=0.0)
    return best, relevant_best


def score_case(case: Case, hits: list[Hit], threshold: float) -> dict[str, Any]:
    """Per-case metrics. Raw scores meet the threshold (>=, like search_knowledge); the
    rounded ones are for display only."""
    ranked = [h.filename for h in hits]
    best, relevant_best = best_scores(case, hits)
    metrics: dict[str, Any]
    if not case.relevant:
        metrics = {
            "best_score": round(best, 4),
            "false_positive": best >= threshold,
            "lure_top1": bool(hits) and hits[0].filename in case.hard_negatives
            if case.hard_negatives
            else None,
        }
    else:
        relevant = [label.doc for label in case.relevant]
        grades = {label.doc: label.grade for label in case.relevant}
        top = hits[:TOP_K]
        kept = [h.filename for h in top if h.score >= threshold]  # what search_knowledge passes on
        distinct = list(dict.fromkeys(ranked[:TOP_K]))
        metrics = {}
        for k in KS:
            metrics[f"doc_recall@{k}"] = round(recall_at_k(ranked, relevant, k), 4)
        for k in KS:
            found = sum(
                any(h.filename == label.doc and contains(h.text, label.evidence) for h in hits[:k])
                for label in case.relevant
            )
            metrics[f"evidence_recall@{k}"] = round(found / len(case.relevant), 4)
        metrics |= {
            f"kept_doc_recall@{TOP_K}": round(recall_at_k(kept, relevant, TOP_K), 4),
            "mrr@10": round(mrr(ranked, relevant, DEPTH), 4),
            "ndcg@5": round(ndcg_at_k(ranked, grades, 5), 4),
            "ndcg@10": round(ndcg_at_k(ranked, grades, 10), 4),
            f"chunk_precision@{TOP_K}": round(precision_at_k(ranked, relevant, TOP_K), 4),
            f"doc_precision@{TOP_K}": round(precision_at_k(distinct, relevant, TOP_K), 4),
            "hard_negative_outranks": _hard_negative_outranks(ranked, case),
            "best_score": round(best, 4),
            "relevant_best_score": round(relevant_best, 4),
            "grounded": relevant_best >= threshold,
        }
    return {
        "case_id": case.id,
        "category": case.category,
        "language": case.language,
        "tenant": case.tenant,
        "query": case.query,
        "expected": [{"doc": label.doc, "grade": label.grade} for label in case.relevant],
        "hard_negatives": list(case.hard_negatives),
        "retrieved": [{"doc": h.filename, "score": round(h.score, 4)} for h in hits],
        "metrics": metrics,
    }


def _mean(values: list[float]) -> float:
    return round(statistics.fmean(values), 4)


_FLAGS = ("hard_negative_outranks", "grounded", "best_score", "relevant_best_score")


def _rate(flags: list[bool]) -> float | None:
    return _mean([float(f) for f in flags]) if flags else None


def _families(rows: list[dict[str, Any]]) -> dict[str, Any]:
    positives = [r["metrics"] for r in rows if "grounded" in r["metrics"]]
    absent = [r for r in rows if "false_positive" in r["metrics"]]
    out: dict[str, Any] = {"positives": None, "no_answer": None, "hidden_answer": None}
    if positives:
        keys = [k for k in positives[0] if k not in _FLAGS]
        found = sum(m["doc_recall@5"] > 0 for m in positives)
        out["positives"] = {"cases": len(positives), "found@5": found}
        out["positives"]["missed@5"] = len(positives) - found  # no relevant document in the top 5
        out["positives"] |= {k: _mean([m[k] for m in positives]) for k in keys}
        out["positives"] |= {
            "grounded_rate": _rate([m["grounded"] for m in positives]),
            "mean_best_score": _mean([m["best_score"] for m in positives]),
        }
        pools = [r["pool_chunks"] for r in rows if "pool_chunks" in r]
        if pools:  # a pool under 2 x depth makes deep @k cheap: compare with chance_doc_recall
            out["positives"] |= {
                "min_pool_chunks": min(pools),
                "small_pool": min(pools) < 2 * DEPTH,
            }
    for family, members in (
        ("no_answer", [r for r in absent if r["category"] != "metadata"]),
        ("hidden_answer", [r for r in absent if r["category"] == "metadata"]),
    ):
        if members:
            flags = [r["metrics"]["false_positive"] for r in members]
            fpr = _mean([float(f) for f in flags])
            lures = [r["metrics"]["lure_top1"] for r in members]
            out[family] = {
                "cases": len(members),
                "false_positives": sum(flags),
                "false_positive_rate": fpr,
                "accuracy": round(1 - fpr, 4),
                "mean_best_score": _mean([r["metrics"]["best_score"] for r in members]),
                "lure_top1_rate": _rate([f for f in lures if f is not None]),
            }
    flagged = [m["hard_negative_outranks"] for m in positives]
    flagged = [f for f in flagged if f is not None]
    out["hard_negatives"] = {"cases": len(flagged), "outranked_rate": _rate(flagged)}
    return out


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Metric families kept apart, never pooled:

    - positives: coverage and ranking over cases with a relevant document;
    - no_answer: the `no_answer` category; hidden_answer: metadata cases whose only source is
      another tenant's or not READY;
    - hard_negatives: positives with a labelled lure;
    - unreadable_queries: queries the tokenizer maps to [UNK] only. They carry no meaning for the
      model, so the families above leave them out and this block reports their own outcomes;
    - all_cases: the same families over readable and unreadable rows together.
    """
    readable = [r for r in rows if r.get("known_tokens", 1) > 0]
    unreadable = [r for r in rows if r.get("known_tokens", 1) == 0]
    answerable = sum("grounded" in r["metrics"] for r in unreadable)
    return _families(readable) | {
        "unreadable_queries": {
            "cases": len(unreadable),
            "answerable": answerable,
            "unanswerable": len(unreadable) - answerable,
            "distinct_encodings": len({tuple(r["query_tokens"]) for r in unreadable}),
            **_families(unreadable),
        },
        "all_cases": {"cases": len(rows), **_families(rows)},
    }


def chance_metrics(case: Case, pool: dict[str, int]) -> dict[str, float]:
    """What a random ranking of the case tenant's visible chunks (`pool`) would score."""
    counts = [pool.get(label.doc, 0) for label in case.relevant]
    total = sum(pool.values())
    return {f"chance_doc_recall@{k}": round(chance_recall_at_k(counts, total, k), 4) for k in KS}


def groups(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """summarize() per category, language and tenant, keys sorted."""
    out: dict[str, Any] = {}
    for field in ("category", "language", "tenant"):
        values = sorted({r[field] for r in rows})
        out[f"by_{field}"] = {v: summarize([r for r in rows if r[field] == v]) for v in values}
    return out


def result_path(size: int, overlap: int) -> Path:
    return EVALS_DIR / "results" / f"retrieval-v2-c{size}-o{overlap}.json"


def result_text(report: dict[str, Any]) -> str:
    """The committed file's exact bytes for `report`."""
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def run(size: int, overlap: int, threshold: float) -> dict[str, Any]:
    """The full report. No timestamps or latencies, so two runs compare byte for byte."""
    index = benchmark_index(size, overlap)
    docs = load_manifest()
    rows, leaks, prevented = [], 0, 0
    pos_best: list[float] = []  # raw scores of readable cases, for the threshold sweep
    neg_best: list[float] = []
    for case in load_cases():
        hits = index.search(case.tenant, case.query, DEPTH)
        leaks += sum(
            docs[h.filename].tenant != case.tenant or docs[h.filename].status != "READY"
            for h in hits
        )
        unfiltered = index.search(case.tenant, case.query, DEPTH, filtered=False)
        prevented += any(
            docs[h.filename].tenant != case.tenant or docs[h.filename].status != "READY"
            for h in unfiltered
        )
        row = score_case(case, hits, threshold)
        tokens = query_tokens(case.query)
        pool = index.visible_chunks(case.tenant)
        row |= {
            "query_tokens": tokens,
            "known_tokens": sum(t != "[UNK]" for t in tokens),
            "pool_chunks": sum(pool.values()),
        }
        if case.relevant:
            row["metrics"] |= chance_metrics(case, pool)
        if row["known_tokens"] > 0:
            best, relevant_best = best_scores(case, hits)
            (pos_best if case.relevant else neg_best).append(
                relevant_best if case.relevant else best
            )
        rows.append(row)
    summary = summarize(rows)
    summary |= {
        "isolation": {
            # Self-check: the filter ran (always 0 unless search() is broken).
            "filtered_foreign_hits": leaks,
            # Cases whose top-10 would hold another tenant's or a not-READY chunk without it.
            "unfiltered_foreign_cases": prevented,
        },
        # Readable positives (best relevant hit in the top 5) vs readable no- and hidden-answer.
        "threshold_sweep": threshold_sweep(pos_best, neg_best, SWEEP),
    }
    return {
        "dataset": {
            "name": NAME,
            "version": version(),
            "sha256": checksum(),
            "cases": len(rows),
            "documents": len(docs),
        },
        "config": {
            "chunk_size": size,
            "overlap": overlap,
            "threshold": threshold,
            "depth": DEPTH,
            "top_k": TOP_K,
            "sweep": SWEEP,
            "chunks": len(index.index.chunks),
            "embedding_model": get_settings().embedding_model,
            **fingerprint(),
            "platform": platform_tag(),
            "versions": versions(),
        },
        "summary": summary,
        **groups(rows),
        "cases": rows,
    }
