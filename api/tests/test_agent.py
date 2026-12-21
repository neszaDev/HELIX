import asyncio
import time
import uuid
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cli.business_data import seed_business_data
from app.core.config import Settings
from app.core.deps import AuthContext
from app.infrastructure.llm.factory import ModelSlot
from app.infrastructure.llm.fake import FakeChatModel
from app.infrastructure.llm.guarded import GuardedModel
from app.modules.agent.events import Event
from app.modules.agent.models import AgentRun, ToolCall
from app.modules.agent.service import AgentDeps, create_run, run_agent
from app.modules.agent.summary import summarise
from app.modules.auth.models import User
from app.modules.conversations.models import Conversation, Message
from app.modules.tools.base import Tool, ToolOutcome
from app.modules.tools.registry import REGISTRY
from tests.test_llm import Provider429
from tests.test_rag import CEMENT, TILES, add_doc

pytestmark = pytest.mark.anyio


def call(name: str, args: dict[str, Any], n: int = 1) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"c{n}"}])


@pytest.fixture
def maker(db: AsyncSession) -> async_sessionmaker[AsyncSession]:
    assert db.bind is not None
    return async_sessionmaker(db.bind, expire_on_commit=False)  # type: ignore[arg-type]


async def run(
    db: AsyncSession,
    maker: async_sessionmaker[AsyncSession],
    user: User,
    settings: Settings,
    chat: FakeChatModel,
    text: str,
) -> tuple[list[Event], AgentRun]:
    auth = AuthContext(user.id, user.organization_id, "EMPLOYEE", False, uuid.uuid4())
    conv = Conversation(organization_id=user.organization_id, user_id=user.id, title="t")
    db.add(conv)
    await db.commit()
    agent_run = await create_run(db, auth, conv.id, text)
    guarded = GuardedModel(
        [ModelSlot("fake", "fake", chat)], maker, user.organization_id, agent_run.id, settings
    )
    deps = AgentDeps(auth, maker, settings, agent_run.id, guarded, time.perf_counter())
    events = [e async for e in run_agent(deps, conv.id, [], text)]
    await db.refresh(agent_run)
    return events, agent_run


async def tool_rows(db: AsyncSession, run_id: uuid.UUID) -> list[ToolCall]:
    stmt = select(ToolCall).where(ToolCall.agent_run_id == run_id).order_by(ToolCall.step)
    return list(await db.scalars(stmt))


def names(events: list[Event]) -> list[str]:
    return [e.name for e in events]


async def test_agent_calls_order_tool_for_order_question(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    await seed_business_data(db, org_a.organization_id)
    events, agent_run = await run(db, maker, org_a, app_settings, FakeChatModel(), "Check ORD-1042")
    rows = await tool_rows(db, agent_run.id)
    assert [(r.tool_name, r.status, r.arguments) for r in rows] == [
        ("get_order_status", "SUCCEEDED", {"order_number": "ORD-1042"})
    ]
    assert rows[0].result is not None and rows[0].result["status"] == "PARTIALLY_DELIVERED"
    answer = "".join(e.data["content"] for e in events if e.name == "token")
    assert "ORD-1042 is partially delivered" in answer
    assert agent_run.status == "COMPLETED" and agent_run.iterations == 2
    assert names(events)[0] == "run" and names(events)[-2:] == ["usage", "done"]
    msg = await db.scalar(select(Message).where(Message.agent_run_id == agent_run.id))
    assert msg is not None and msg.role == "assistant" and "partially delivered" in msg.content
    assert events[-1].data == {
        "run_id": str(agent_run.id),
        "status": "COMPLETED",
        "message_id": str(msg.id),
    }


async def test_malformed_tool_args_marked_failed_run_continues(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    script = [
        call("get_order_status", {"order_number": "1042"}),
        AIMessage("Please give the full order number."),
    ]
    events, agent_run = await run(
        db, maker, org_a, app_settings, FakeChatModel(script=script), "order?"
    )
    rows = await tool_rows(db, agent_run.id)
    assert [(r.tool_name, r.status) for r in rows] == [("get_order_status", "FAILED")]
    assert rows[0].error_message is not None and "order_number" in rows[0].error_message
    result = next(e for e in events if e.name == "step_result")
    assert result.data["status"] == "FAILED"
    assert agent_run.status == "COMPLETED"


async def test_unknown_tool_name_rejected(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    script = [call("run_sql", {"query": "DROP TABLE users"}), AIMessage("I can't do that.")]
    events, agent_run = await run(db, maker, org_a, app_settings, FakeChatModel(script=script), "x")
    assert await tool_rows(db, agent_run.id) == []  # the DB allowlist never sees it
    step = next(e for e in events if e.name == "step_result")
    assert step.data["status"] == "FAILED" and "unknown tool" in step.data["result_preview"]
    assert agent_run.status == "COMPLETED"
    assert agent_run.reasoning_summary is not None and "run_sql" in agent_run.reasoning_summary


async def test_tool_args_cannot_carry_org_id(
    db: AsyncSession,
    maker: async_sessionmaker[AsyncSession],
    org_a: User,
    org_b: User,
    app_settings: Settings,
) -> None:
    await seed_business_data(db, org_b.organization_id)
    args = {"order_number": "ORD-1042", "org_id": str(org_b.organization_id)}
    script = [call("get_order_status", args), AIMessage("done")]
    _, agent_run = await run(db, maker, org_a, app_settings, FakeChatModel(script=script), "x")
    rows = await tool_rows(db, agent_run.id)
    assert rows[0].status == "FAILED" and rows[0].result is None


async def test_max_iterations_stops_run(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    loop = FakeChatModel(script=[call("lookup_product", {"query": "tile"})])
    s = app_settings.model_copy(update={"agent_max_iterations": 3})
    events, agent_run = await run(db, maker, org_a, s, loop, "find tiles")
    assert agent_run.iterations == 3 and len(await tool_rows(db, agent_run.id)) == 3
    assert (agent_run.status, agent_run.error_code) == ("FAILED", "iteration_limit")
    usage = next(e for e in events if e.name == "usage").data
    assert usage["iterations"] == 3 and usage["budget"]["max_iterations"] == 3


async def test_token_budget_stops_run(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    loop = FakeChatModel(script=[call("lookup_product", {"query": "tile"})])
    s = app_settings.model_copy(
        update={"agent_max_tokens_per_run": 1300, "llm_max_output_tokens": 50}
    )
    _, agent_run = await run(db, maker, org_a, s, loop, "find tiles")
    assert (agent_run.status, agent_run.error_code) == ("FAILED", "token_budget")
    assert 0 < agent_run.input_tokens + agent_run.output_tokens <= 300
    assert agent_run.iterations < s.agent_max_iterations


async def test_tool_timeout_marks_timed_out(
    db: AsyncSession,
    maker: async_sessionmaker[AsyncSession],
    org_a: User,
    app_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def slow(ctx: Any, args: Any) -> ToolOutcome:
        await asyncio.sleep(5)
        return ToolOutcome({})

    original = REGISTRY["lookup_product"]
    monkeypatch.setitem(
        REGISTRY,
        "lookup_product",
        Tool(original.name, original.description, original.args_model, "read", slow),
    )
    script = [call("lookup_product", {"query": "tile"}), AIMessage("The lookup timed out.")]
    s = app_settings.model_copy(update={"tool_timeout_s": 1})
    _, agent_run = await run(db, maker, org_a, s, FakeChatModel(script=script), "tiles")
    rows = await tool_rows(db, agent_run.id)
    assert rows[0].status == "TIMED_OUT" and agent_run.status == "COMPLETED"


async def test_answer_citations_validated_and_persisted(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    await add_doc(db, org_a.organization_id, 1, [TILES, CEMENT])
    script = [
        call("search_knowledge", {"query": "Can I return opened tiles?"}),
        AIMessage("Opened tiles can't be returned [DOC-01 p.1], see also [DOC-99 p.2]."),
    ]
    s = app_settings.model_copy(update={"similarity_threshold": 0.3})
    events, agent_run = await run(db, maker, org_a, s, FakeChatModel(script=script), "Tiles?")
    cites = [e.data for e in events if e.name == "citation"]
    assert [c["code"] for c in cites] == ["DOC-01 p.1"]
    msg = await db.scalar(select(Message).where(Message.agent_run_id == agent_run.id))
    assert (
        msg is not None and msg.content == "Opened tiles can't be returned [DOC-01 p.1], see also."
    )
    assert [c["code"] for c in msg.citations] == ["DOC-01 p.1"]
    assert {"chunk_id", "document_id", "page", "filename", "score"} <= set(msg.citations[0])
    assert [e.data["phase"] for e in events if e.name == "status"][:2] == ["thinking", "retrieving"]


class QuotaOnSecondCall(FakeChatModel):
    async def _astream(self, *args: Any, **kwargs: Any) -> Any:
        if self._calls >= 1:
            raise Provider429("60")
        async for chunk in super()._astream(*args, **kwargs):
            yield chunk


async def test_quota_exhausted_mid_run_fails_cleanly(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    chat = QuotaOnSecondCall(script=[call("lookup_product", {"query": "tile"})])
    events, agent_run = await run(db, maker, org_a, app_settings, chat, "find tiles")
    assert (agent_run.status, agent_run.error_code) == ("FAILED", "quota_exceeded")
    assert [r.status for r in await tool_rows(db, agent_run.id)] == ["SUCCEEDED"]
    msg = await db.scalar(select(Message).where(Message.agent_run_id == agent_run.id))
    assert msg is not None and "quota" in msg.content.lower()
    assert events[-1].name == "done" and events[-1].data["status"] == "FAILED"


def test_reasoning_summary_is_deterministic() -> None:
    steps = [
        {
            "tool": "search_knowledge",
            "status": "SUCCEEDED",
            "arguments": {},
            "result": {"sources": [1, 2, 3]},
        },
        {
            "tool": "get_order_status",
            "status": "SUCCEEDED",
            "arguments": {"order_number": "ORD-1042"},
            "result": {},
        },
        {
            "tool": "lookup_product",
            "status": "TIMED_OUT",
            "arguments": {"query": "tile"},
            "result": None,
        },
        {"tool": "run_sql", "status": "FAILED", "arguments": {}, "result": None},
    ]
    assert summarise(steps, None) == (
        "Searched knowledge (3 sources) → looked up ORD-1042 → product lookup timed out"
        " → rejected unknown tool run_sql → answered"
    )
    assert summarise([], "iteration_limit") == "Stopped: iteration limit reached"


class Hangs(FakeChatModel):
    async def _astream(self, *args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(30)
        yield  # pragma: no cover


async def test_run_timeout_stops_a_hung_model(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    s = app_settings.model_copy(update={"run_timeout_s": 1})
    started = time.perf_counter()
    events, agent_run = await run(db, maker, org_a, s, Hangs(), "anything")
    assert time.perf_counter() - started < 5
    assert (agent_run.status, agent_run.error_code) == ("FAILED", "run_timeout")
    assert events[-1].name == "error" and events[-1].data["code"] == "run_timeout"


async def test_tool_timeout_inside_a_query_keeps_the_run_going(
    db: AsyncSession,
    maker: async_sessionmaker[AsyncSession],
    org_a: User,
    app_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy import text as sql

    async def slow_query(ctx: Any, args: Any) -> ToolOutcome:
        await ctx.db.execute(sql("select pg_sleep(5)"))
        return ToolOutcome({})

    original = REGISTRY["lookup_product"]
    monkeypatch.setitem(
        REGISTRY,
        "lookup_product",
        Tool(original.name, original.description, original.args_model, "read", slow_query),
    )
    script = [call("lookup_product", {"query": "tile"}), AIMessage("The lookup timed out.")]
    s = app_settings.model_copy(update={"tool_timeout_s": 1})
    _, agent_run = await run(db, maker, org_a, s, FakeChatModel(script=script), "tiles")
    rows = await tool_rows(db, agent_run.id)
    assert [r.status for r in rows] == ["TIMED_OUT"] and agent_run.status == "COMPLETED"


async def test_cancelled_run_is_marked_interrupted(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    auth = AuthContext(org_a.id, org_a.organization_id, "EMPLOYEE", False, uuid.uuid4())
    conv = Conversation(organization_id=org_a.organization_id, user_id=org_a.id)
    db.add(conv)
    await db.commit()
    agent_run = await create_run(db, auth, conv.id, "x")
    guarded = GuardedModel(
        [ModelSlot("fake", "fake", Hangs())],
        maker,
        org_a.organization_id,
        agent_run.id,
        app_settings,
    )
    deps = AgentDeps(auth, maker, app_settings, agent_run.id, guarded, time.perf_counter())

    async def consume() -> None:
        async for _ in run_agent(deps, conv.id, [], "x"):
            pass

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await db.refresh(agent_run)
    assert (agent_run.status, agent_run.error_code) == ("FAILED", "interrupted")


async def test_stale_running_runs_are_reaped(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    from datetime import timedelta

    from sqlalchemy import func, update

    from app.modules.agent.service import reap_stale_runs

    auth = AuthContext(org_a.id, org_a.organization_id, "EMPLOYEE", False, uuid.uuid4())
    conv = Conversation(organization_id=org_a.organization_id, user_id=org_a.id)
    db.add(conv)
    await db.commit()
    old = await create_run(db, auth, conv.id, "old")
    fresh = await create_run(db, auth, conv.id, "fresh")
    await db.execute(
        update(AgentRun)
        .where(AgentRun.id == old.id)
        .values(started_at=func.now() - timedelta(seconds=app_settings.run_timeout_s + 120))
    )
    await db.commit()
    assert await reap_stale_runs(db, app_settings) == 1
    await db.refresh(old)
    await db.refresh(fresh)
    assert (old.status, old.error_code) == ("FAILED", "interrupted")
    assert fresh.status == "RUNNING"


def test_budget_estimate_counts_tool_schemas_with_margin() -> None:
    import json

    from langchain_core.messages import HumanMessage

    from app.infrastructure.embeddings import count_tokens
    from app.infrastructure.llm.guarded import tool_schemas
    from app.modules.agent.nodes import budget_estimate

    messages = [HumanMessage("Check ORD-1042")]
    tools = list(REGISTRY.values())
    bare = count_tokens("Check ORD-1042[]") + count_tokens(json.dumps(tool_schemas(tools)))
    assert budget_estimate(messages, tools) >= int(bare * 1.15)
