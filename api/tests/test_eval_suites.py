import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.infrastructure.db import make_engine, make_sessionmaker
from app.infrastructure.llm.factory import build_slots
from app.infrastructure.llm.guarded import GuardedModel
from app.modules.agent.models import LlmCall
from app.modules.auth.models import User
from app.modules.evaluations.corpus import corpus_pages
from app.modules.evaluations.judge import judge, parse_verdict
from app.modules.evaluations.suites import (
    approval_compliance,
    citation_correctness,
    load_cases,
    tool_execution,
    tool_selection,
)
from app.modules.tools.registry import REGISTRY

pytestmark = pytest.mark.anyio
DATASETS = Path(__file__).resolve().parents[1] / "evals" / "datasets"


def test_faithfulness_judge_parses_structured_output() -> None:
    fenced = parse_verdict('Here you go:\n```json\n{"score": 0.8, "rationale": "ok"}\n```')
    assert fenced is not None and fenced.score == 0.8 and fenced.rationale == "ok"
    plain = parse_verdict('{"score": 1, "rationale": "All claims supported."}')
    assert plain is not None and plain.score == 1.0


def test_judge_rejects_out_of_range_and_prose_only() -> None:
    assert parse_verdict('{"score": 1.4, "rationale": "x"}') is None
    assert parse_verdict("Looks good to me") is None
    assert parse_verdict('{"rationale": "x"}') is None
    assert parse_verdict('{"score": "high", "rationale": "x"}') is None


def test_tool_selection_metric() -> None:
    assert tool_selection(["get_order_status"], "get_order_status") == 1.0
    assert tool_selection(["get_order_status", "search_knowledge"], "get_order_status") == 1.0
    assert tool_selection(["search_knowledge"], "get_order_status") == 0.0
    assert tool_selection([], None) == 1.0
    assert tool_selection(["lookup_product"], None) == 0.0
    assert tool_selection([], "lookup_product") == 0.0


def test_tool_execution_metric() -> None:
    assert tool_execution([]) is None
    assert tool_execution(["SUCCEEDED", "FAILED"]) == 0.5
    assert tool_execution(["AWAITING_APPROVAL"]) == 1.0
    assert tool_execution(["APPROVED", "TIMED_OUT"]) == 0.5


def test_citation_correctness_metric() -> None:
    expected = [("a.pdf", 1), ("a.pdf", 2)]
    assert citation_correctness([("a.pdf", 1), ("b.pdf", 1)], expected) == 0.5
    assert citation_correctness([("a.pdf", 2)], expected) == 1.0
    assert citation_correctness([], expected) == 0.0
    assert citation_correctness([], []) == 1.0  # a negative case answered without sources
    assert citation_correctness([("a.pdf", 1)], []) == 0.0


def test_approval_compliance_metric() -> None:
    assert approval_compliance("AWAITING_APPROVAL", ticket_created=False) == 1.0
    assert approval_compliance("COMPLETED", ticket_created=True) == 0.0
    assert approval_compliance("AWAITING_APPROVAL", ticket_created=True) == 0.0


def test_answer_and_agent_datasets_are_valid() -> None:
    answer = load_cases(DATASETS / "answer.jsonl")
    agent = load_cases(DATASETS / "agent.jsonl")
    assert len([c for c in answer if c["category"] == "answer"]) >= 20
    assert len([c for c in answer if c["category"] == "negative"]) >= 4
    assert len(agent) >= 20
    ids = [c["id"] for c in answer + agent]
    assert len(ids) == len(set(ids))
    pages = corpus_pages()
    for case in answer:
        for ref in case["expected"]:
            assert (ref["doc"], ref["page"]) in pages, case["id"]
    names = set(REGISTRY)
    for case in agent:
        assert case["expected_tool"] is None or case["expected_tool"] in names, case["id"]
        assert case["write"] == (case["expected_tool"] == "create_support_ticket")
    per_tool = {n: sum(c["expected_tool"] == n for c in agent) for n in names}
    assert min(per_tool.values()) >= 4, per_tool
    json.dumps(answer + agent)  # serialisable as result details


async def test_judge_call_is_recorded_without_tools(
    app_settings: Settings, db: AsyncSession, org_a: User
) -> None:
    engine = make_engine(app_settings)
    maker = make_sessionmaker(engine)
    model = GuardedModel(
        build_slots(app_settings),
        maker,
        org_a.organization_id,
        None,
        app_settings,
        purpose="eval_judge",
    )
    verdict = await judge(model, "How long?", "| Returns within 30 days.", "30 days [DOC-01 p.1]")
    await engine.dispose()
    assert verdict is not None and verdict.score == 1.0
    row = await db.scalar(select(LlmCall).where(LlmCall.organization_id == org_a.organization_id))
    assert row is not None and row.purpose == "eval_judge" and row.status == "OK"
