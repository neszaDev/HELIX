import json
import uuid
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
from app.modules.evaluations.judge import JUDGE_MARKER, judge, judge_messages, parse_verdict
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
    messages = judge_messages("How long?", "| Returns within 30 days.", "30 days [DOC-01 p.1]")
    verdict, _ = await judge(model, messages)
    await engine.dispose()
    assert verdict is not None and verdict.score == 1.0
    row = await db.scalar(select(LlmCall).where(LlmCall.organization_id == org_a.organization_id))
    assert row is not None and row.purpose == "eval_judge" and row.status == "OK"


# --- Task 5: the full suite against the fake provider -------------------------------------------

from typing import Any  # noqa: E402

from sqlalchemy import func  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402

from app.cli.business_data import seed_business_data  # noqa: E402
from app.cli.seed import seed_demo, seed_demo_documents  # noqa: E402
from app.infrastructure.llm.factory import ModelSlot  # noqa: E402
from app.infrastructure.llm.fake import FakeChatModel  # noqa: E402
from app.modules.agent.models import AgentRun  # noqa: E402
from app.modules.evaluations.models import EvaluationResult  # noqa: E402
from app.modules.evaluations.service import run_full_eval  # noqa: E402
from app.modules.tools.models import SupportTicket  # noqa: E402
from tests.test_llm import Provider429  # noqa: E402

SEVEN = (
    "recall_at_k",
    "context_precision",
    "context_recall",
    "faithfulness",
    "citation_correctness",
    "tool_selection_accuracy",
    "tool_execution_success",
)


@pytest.fixture
async def demo(db: AsyncSession) -> Any:
    seeded = await seed_demo(db)
    await seed_business_data(db, seeded.org.id)
    await seed_demo_documents(db, seeded)
    return seeded


def maker_for(db: AsyncSession) -> async_sessionmaker[AsyncSession]:
    assert db.bind is not None
    return async_sessionmaker(db.bind, expire_on_commit=False)  # type: ignore[arg-type]


async def full(
    db: AsyncSession, demo: Any, settings: Settings, chat: FakeChatModel, **kw: Any
) -> Any:
    slots = [ModelSlot("fake", "fake", chat)]
    return await run_full_eval(db, maker_for(db), settings, slots, demo.org.id, demo.admin.id, **kw)


async def test_full_eval_persists_all_seven_metrics(
    db: AsyncSession, demo: Any, app_settings: Settings
) -> None:
    run = await full(db, demo, app_settings, FakeChatModel())
    assert run.status == "COMPLETED", run.summary
    assert run.dataset_name == "helix-full" and run.dataset_version.startswith("1-")
    for metric in SEVEN:
        assert isinstance(run.summary[metric], float), metric
    assert run.summary["approval_gate_compliance"] == 1.0
    assert run.summary["stopped"] is None
    assert run.config["llm"] == "fake/fake"
    categories = set(
        await db.scalars(
            select(EvaluationResult.category).where(EvaluationResult.evaluation_run_id == run.id)
        )
    )
    assert {"retrieval", "negative", "answer", "agent"} <= categories
    waiting = select(func.count()).where(AgentRun.status == "AWAITING_APPROVAL")
    assert await db.scalar(waiting) == 0
    assert await db.scalar(select(func.count()).select_from(SupportTicket)) == 0


async def test_judge_is_cached_by_judge_key(
    db: AsyncSession, demo: Any, app_settings: Settings
) -> None:
    judged = select(func.count()).where(LlmCall.purpose == "eval_judge")
    await full(db, demo, app_settings, FakeChatModel(), limit=2)
    first = await db.scalar(judged)
    assert first and first > 0
    await full(db, demo, app_settings, FakeChatModel(), limit=2)
    assert await db.scalar(judged) == first


class QuotaFromThirdCall(FakeChatModel):
    async def _astream(self, *args: Any, **kwargs: Any) -> Any:
        if self._calls >= 2:
            raise Provider429(None)  # no Retry-After: the breaker stays open until midnight
        async for chunk in super()._astream(*args, **kwargs):
            yield chunk


async def test_suite_stops_on_quota_and_keeps_scored_cases(
    db: AsyncSession, demo: Any, app_settings: Settings
) -> None:
    run = await full(db, demo, app_settings, QuotaFromThirdCall())
    assert run.status == "FAILED" and run.summary["stopped"] == "quota_exceeded"
    rows = list(
        await db.scalars(
            select(EvaluationResult.category).where(EvaluationResult.evaluation_run_id == run.id)
        )
    )
    assert rows.count("retrieval") >= 40 and rows.count("answer") >= 1
    waiting = select(func.count()).where(AgentRun.status == "AWAITING_APPROVAL")
    assert await db.scalar(waiting) == 0


async def test_an_unexpected_case_error_keeps_the_cases_already_scored(
    db: AsyncSession, demo: Any, app_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # brief §9 M8: one exception in a case used to drop every row the suite had scored
    from app.modules.evaluations import suites

    real, calls = suites.run_case, 0

    async def third_case_breaks(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("boom")
        return await real(*args, **kwargs)

    monkeypatch.setattr(suites, "run_case", third_case_breaks)
    run = await full(db, demo, app_settings, FakeChatModel())
    assert run.status == "FAILED" and run.summary["stopped"] == "internal_error"
    rows = list(
        await db.scalars(
            select(EvaluationResult.category).where(EvaluationResult.evaluation_run_id == run.id)
        )
    )
    assert rows.count("retrieval") >= 40 and rows.count("answer") == 2


class JudgeRateLimitedOnce(FakeChatModel):
    tripped: bool = False

    async def _astream(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        if not self.tripped and JUDGE_MARKER in str(messages[0].content):
            self.tripped = True
            raise Provider429("1")  # a per-minute limit: the breaker reopens in a second
        async for chunk in super()._astream(messages, *args, **kwargs):
            yield chunk


async def test_a_rate_limited_judge_waits_for_the_breaker_and_scores_the_case(
    db: AsyncSession, demo: Any, app_settings: Settings
) -> None:
    chat = JudgeRateLimitedOnce()
    run = await full(db, demo, app_settings, chat, limit=2)
    assert chat.tripped
    assert run.status == "COMPLETED" and run.summary["stopped"] is None, run.summary
    judged = await db.scalars(
        select(EvaluationResult.details).where(
            EvaluationResult.evaluation_run_id == run.id, EvaluationResult.category == "answer"
        )
    )
    assert all("judge_error" not in d for d in judged)


def test_judge_rejects_a_boolean_score() -> None:
    assert parse_verdict('{"score": true, "rationale": "x"}') is None


async def test_a_failed_run_is_not_judged_and_does_not_pass() -> None:
    from app.modules.evaluations.suites import Outcome, _score_answer

    class Unreachable:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError("the judge was called for a failed run")

    stopped = Outcome(
        uuid.uuid4(), "FAILED", "iteration_limit", [], [], "I stopped.", [], "", False
    )
    for category in ("answer", "negative"):
        case = {"id": "c", "category": category, "question": "q", "expected": []}
        row = await _score_answer(Unreachable(), case, stopped, {})  # type: ignore[arg-type]
        assert "faithfulness" not in row["metrics"]
        assert row["details"]["judge_error"] == "run_failed"
        assert row["passed"] is False


async def test_a_full_suite_keeps_its_slot_past_the_retrieval_stale_window(
    db: AsyncSession, demo: Any
) -> None:
    from datetime import UTC, datetime, timedelta

    from app.core.errors import ApiError
    from app.modules.evaluations.models import EvaluationRun
    from app.modules.evaluations.service import _claim

    long_run = EvaluationRun(
        organization_id=demo.org.id,
        dataset_name="helix-full",
        dataset_version="1-x",
        config={},
        status="RUNNING",
        started_at=datetime.now(UTC) - timedelta(minutes=30),
    )
    db.add(long_run)
    await db.commit()
    with pytest.raises(ApiError) as err:
        await _claim(db, demo.org.id, None, "helix-core", "1-y", {})
    assert err.value.status_code == 409


async def test_the_judge_sees_the_context_the_agent_retrieved(
    db: AsyncSession, demo: Any, app_settings: Settings
) -> None:
    """Stored tool results drop `context` (no document text in traces); the harness rebuilds it."""
    from app.core.deps import AuthContext
    from app.modules.conversations.models import Conversation
    from app.modules.evaluations.suites import run_case

    auth = AuthContext(demo.admin.id, demo.org.id, "ADMIN", False, uuid.uuid4())
    conv = Conversation(organization_id=demo.org.id, user_id=demo.admin.id, title="ctx")
    db.add(conv)
    await db.commit()
    slots = [ModelSlot("fake", "fake", FakeChatModel())]
    question = "Can a customer return opened boxes of floor tiles?"
    outcome = await run_case(maker_for(db), app_settings, slots, auth, conv.id, question)
    assert outcome.tools == ["search_knowledge"]
    assert "DOC-01" in outcome.context and "tiles" in outcome.context.lower()


def test_an_agent_case_whose_run_failed_does_not_pass() -> None:
    from app.modules.evaluations.suites import Outcome, _score_agent

    case = {"id": "agt", "question": "q", "expected_tool": "lookup_product", "write": False}
    good_call = (["lookup_product"], ["SUCCEEDED"])
    failed = Outcome(uuid.uuid4(), "FAILED", "internal_error", *good_call, "", [], "", False)
    row = _score_agent(case, failed)
    assert row["metrics"] == {"tool_selection_accuracy": 1.0, "tool_execution_success": 1.0}
    assert row["passed"] is False and row["details"]["error_code"] == "internal_error"
    done = Outcome(uuid.uuid4(), "COMPLETED", None, *good_call, "a", [], "", False)
    assert _score_agent(case, done)["passed"] is True


async def test_an_agent_only_run_scores_just_the_agent_cases(
    db: AsyncSession, demo: Any, app_settings: Settings
) -> None:
    run = await full(db, demo, app_settings, FakeChatModel(), limit=2, agent_only=True)
    assert run.status == "COMPLETED", run.summary
    assert run.dataset_name == "helix-agent" and run.dataset_version.startswith("1-")
    categories = set(
        await db.scalars(
            select(EvaluationResult.category).where(EvaluationResult.evaluation_run_id == run.id)
        )
    )
    assert categories == {"agent"}
    assert run.summary["agent_cases"] == 2 and run.summary["answer_cases"] == 0
    assert "recall_at_k" not in run.summary and "faithfulness" not in run.summary
    judged = select(func.count()).where(LlmCall.purpose == "eval_judge")
    assert await db.scalar(judged) == 0
