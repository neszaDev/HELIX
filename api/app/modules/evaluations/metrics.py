"""Deterministic retrieval metrics (no LLM judge).

Refs are (filename, page) pairs in v1 and document ids in v2; one entry per retrieved chunk, so a
document can repeat.
"""

import math
import statistics
from collections.abc import Hashable, Mapping, Sequence

Ref = tuple[str, int | None]


def recall_at_k(retrieved: Sequence[Hashable], expected: Sequence[Hashable], k: int) -> float:
    wanted = set(expected)
    return len(wanted & set(retrieved[:k])) / len(wanted) if wanted else 0.0


def precision_at_k(retrieved: Sequence[Hashable], expected: Sequence[Hashable], k: int) -> float:
    top = retrieved[:k]
    return sum(ref in set(expected) for ref in top) / len(top) if top else 0.0


def mrr(retrieved: Sequence[Hashable], expected: Sequence[Hashable], k: int) -> float:
    wanted = set(expected)
    return next((1 / rank for rank, ref in enumerate(retrieved[:k], 1) if ref in wanted), 0.0)


def ndcg_at_k[H: Hashable](retrieved: Sequence[H], grades: Mapping[H, int], k: int) -> float:
    """Graded nDCG (gain 2^grade - 1) over the first k results; a repeated ref gains only once."""
    seen: set[H] = set()
    dcg = 0.0
    for rank, ref in enumerate(retrieved[:k], 1):
        if ref in grades and ref not in seen:
            dcg += (2 ** grades[ref] - 1) / math.log2(rank + 1)
        seen.add(ref)
    ideal = sorted(grades.values(), reverse=True)[:k]
    idcg = sum((2**g - 1) / math.log2(rank + 1) for rank, g in enumerate(ideal, 1))
    return dcg / idcg if idcg else 0.0


def chance_recall_at_k(chunk_counts: Sequence[int], total: int, k: int) -> float:
    """Expected recall@k of a uniformly random ranking of `total` chunks, where each relevant
    document owns `chunk_counts[i]` of them. A small pool makes high recall@k cheap."""
    if not chunk_counts:
        return 0.0
    k = min(k, total)
    return statistics.fmean(1 - math.comb(total - c, k) / math.comb(total, k) for c in chunk_counts)


def context_recall(context: str, facts: list[str]) -> float:
    """Share of expected fact phrases present in the retrieved text (case-insensitive)."""
    text = context.lower()
    return sum(f.lower() in text for f in facts) / len(facts) if facts else 0.0


def context_precision(chunks: list[str], facts: list[str]) -> float:
    """Share of retrieved chunks that contain at least one expected fact phrase."""
    if not chunks:
        return 0.0
    lowered = [f.lower() for f in facts]
    return sum(any(f in c.lower() for f in lowered) for c in chunks) / len(chunks)


def threshold_sweep(
    positive_best: list[float], negative_best: list[float], thresholds: list[float]
) -> list[dict[str, float]]:
    """Per threshold: positives still grounded, negatives rejected, and their mean (balanced)."""
    rows = []
    for t in thresholds:
        grounded = sum(s >= t for s in positive_best) / len(positive_best) if positive_best else 0.0
        rejected = sum(s < t for s in negative_best) / len(negative_best) if negative_best else 0.0
        rows.append(
            {
                "threshold": t,
                "positive_grounded": round(grounded, 4),
                "negative_rejected": round(rejected, 4),
                "balanced": round((grounded + rejected) / 2, 4),
            }
        )
    return rows


def choose_threshold(sweep: list[dict[str, float]]) -> float:
    best = max(row["balanced"] for row in sweep)
    return min(row["threshold"] for row in sweep if row["balanced"] == best)
