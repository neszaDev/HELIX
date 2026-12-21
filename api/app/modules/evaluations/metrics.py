"""Deterministic retrieval metrics (no LLM judge). Refs are (filename, page) pairs."""

Ref = tuple[str, int | None]


def recall_at_k(retrieved: list[Ref], expected: list[Ref], k: int) -> float:
    wanted = set(expected)
    return len(wanted & set(retrieved[:k])) / len(wanted) if wanted else 0.0


def precision_at_k(retrieved: list[Ref], expected: list[Ref], k: int) -> float:
    top = retrieved[:k]
    return sum(ref in set(expected) for ref in top) / len(top) if top else 0.0


def mrr(retrieved: list[Ref], expected: list[Ref], k: int) -> float:
    wanted = set(expected)
    return next((1 / rank for rank, ref in enumerate(retrieved[:k], 1) if ref in wanted), 0.0)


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
