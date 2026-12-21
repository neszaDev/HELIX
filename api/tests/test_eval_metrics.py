import pytest

from app.modules.evaluations.metrics import (
    choose_threshold,
    context_precision,
    context_recall,
    mrr,
    precision_at_k,
    recall_at_k,
    threshold_sweep,
)

RETRIEVED = [("a.pdf", 1), ("b.pdf", 2), ("c.txt", None)]
EXPECTED = [("b.pdf", 2), ("d.pdf", 1)]


def test_metrics_known_values() -> None:
    assert recall_at_k(RETRIEVED, EXPECTED, 3) == 0.5
    assert recall_at_k(RETRIEVED, EXPECTED, 1) == 0.0
    assert precision_at_k(RETRIEVED, EXPECTED, 3) == pytest.approx(1 / 3)
    assert precision_at_k([], EXPECTED, 5) == 0.0
    assert mrr(RETRIEVED, EXPECTED, 3) == 0.5
    assert mrr(RETRIEVED, [("z.pdf", 9)], 3) == 0.0
    facts = ["5 to 10 business days", "45 euros", "250 euros"]
    assert context_recall(
        "Refunds take 5 to 10 Business Days. Fee: 45 EUROS.", facts
    ) == pytest.approx(2 / 3)
    assert context_recall("anything", []) == 0.0
    assert context_precision(["has 45 euros", "nothing", "250 Euros here"], facts) == pytest.approx(
        2 / 3
    )
    assert context_precision([], facts) == 0.0


def test_threshold_sweep_and_choice() -> None:
    sweep = threshold_sweep([0.8, 0.6], [0.5, 0.7], [0.55, 0.65, 0.75])
    assert [(s["threshold"], s["positive_grounded"], s["negative_rejected"]) for s in sweep] == [
        (0.55, 1.0, 0.5),
        (0.65, 0.5, 0.5),
        (0.75, 0.5, 1.0),
    ]
    assert [s["balanced"] for s in sweep] == [0.75, 0.5, 0.75]
    assert choose_threshold(sweep) == 0.55  # ties go to the lower threshold
