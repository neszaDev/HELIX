import hashlib
import json
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.modules.evaluations.corpus import corpus_index
from app.modules.evaluations.metrics import (
    Ref,
    choose_threshold,
    context_precision,
    context_recall,
    mrr,
    precision_at_k,
    recall_at_k,
    threshold_sweep,
)

EVALS_DIR = Path(__file__).resolve().parents[3] / "evals"
DATASETS = {"helix-core": EVALS_DIR / "datasets" / "retrieval.jsonl"}
DATASET_MAJOR = "1"
SWEEP = [round(0.30 + 0.05 * i, 2) for i in range(11)]  # 0.30 … 0.80


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    category: str  # "retrieval" (answerable) or "negative"
    question: str
    expected: list[Ref]
    facts: list[str]


@dataclass(frozen=True, slots=True)
class Dataset:
    name: str
    version: str  # "<major>-<sha256 prefix of the file>"
    cases: list[Case]


def load_dataset(name: str) -> Dataset:
    raw = DATASETS[name].read_bytes()
    cases = []
    for line in raw.decode().splitlines():
        row = json.loads(line)
        expected = [(e["doc"], e["page"]) for e in row["expected"]]
        cases.append(Case(row["id"], row["category"], row["question"], expected, row["facts"]))
    return Dataset(name, f"{DATASET_MAJOR}-{hashlib.sha256(raw).hexdigest()[:8]}", cases)


def evaluate(
    dataset: Dataset, config: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Score every case; returns (summary, per-case rows). CPU-bound: call off the event loop."""
    index = corpus_index(config["chunk_size"], config["overlap"])
    k, threshold = config["top_k"], config["threshold"]
    rows, pos_best, neg_best = [], [], []
    for case in dataset.cases:
        started = time.perf_counter()
        hits = index.search(case.question, k)
        latency = round((time.perf_counter() - started) * 1000)
        refs: list[Ref] = [(h.filename, h.page) for h in hits]
        best = hits[0].score if hits else 0.0
        if case.category == "negative":
            neg_best.append(best)
            metrics = {"best_score": round(best, 4)}
            passed = best < threshold
        else:
            pos_best.append(best)
            metrics = {
                "recall_at_k": recall_at_k(refs, case.expected, k),
                "precision_at_k": precision_at_k(refs, case.expected, k),
                "mrr": mrr(refs, case.expected, k),
                "context_recall": context_recall(" ".join(h.text for h in hits), case.facts),
                "context_precision": context_precision([h.text for h in hits], case.facts),
                "best_score": round(best, 4),
            }
            passed = metrics["mrr"] > 0 and best >= threshold
        rows.append(
            {
                "case_id": case.id,
                "category": case.category,
                "metrics": metrics,
                "passed": passed,
                "latency_ms": latency,
                "details": {
                    "question": case.question,
                    "expected": [{"doc": d, "page": p} for d, p in case.expected],
                    "retrieved": [
                        {"doc": h.filename, "page": h.page, "score": round(h.score, 4)}
                        for h in hits
                    ],
                },
            }
        )
    positives = [r["metrics"] for r in rows if r["category"] == "retrieval"]
    sweep = threshold_sweep(pos_best, neg_best, SWEEP)
    summary: dict[str, Any] = {
        name: round(statistics.fmean(m[name] for m in positives), 4)
        for name in ("recall_at_k", "precision_at_k", "mrr", "context_recall", "context_precision")
    }
    summary |= threshold_sweep(pos_best, neg_best, [threshold])[0] | {"threshold": threshold}
    summary |= {
        "negative_rejection": summary.pop("negative_rejected"),
        "cases": len(rows),
        "positives": len(pos_best),
        "negatives": len(neg_best),
        "passed": sum(r["passed"] for r in rows),
        "threshold_sweep": sweep,
        "best_threshold": choose_threshold(sweep),
    }
    return summary, rows
