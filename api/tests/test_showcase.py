import uuid
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.business_data import seed_business_data
from app.cli.record_showcase import SHOWCASE_PROMPTS, record
from app.cli.seed import seed_demo, seed_demo_documents
from app.core.config import Settings
from app.infrastructure.llm.factory import ModelSlot
from app.infrastructure.llm.fake import FakeChatModel
from app.infrastructure.llm.guarded import GuardedModel
from app.main import create_app
from app.modules.agent.models import AgentRun, LlmCall, ToolCall
from app.modules.auth.models import User
from app.modules.conversations.models import Conversation, Message
from app.modules.tools.models import SupportTicket
from tests.test_chat_api import parse_sse
from tests.test_eval_suites import maker_for

pytestmark = pytest.mark.anyio
SHOWCASE = "/api/v1/showcase/runs"
ANSWER = "Opened boxes can be returned within 30 days [DOC-01 p.1]"
CITATION = {
    "code": "DOC-01 p.1",
    "chunk_id": str(uuid.uuid4()),
    "document_id": str(uuid.uuid4()),
    "page": 1,
    "filename": "01-returns-and-refunds.pdf",
    "score": 0.81,
}


async def recorded(
    db: AsyncSession,
    user: User,
    *,
    showcase: bool = True,
    tool: str = "search_knowledge",
    status: str = "SUCCEEDED",
) -> AgentRun:
    conv = Conversation(organization_id=user.organization_id, user_id=user.id, title="rec")
    db.add(conv)
    await db.flush()
    run = AgentRun(
        organization_id=user.organization_id,
        conversation_id=conv.id,
        user_id=user.id,
        run_number=7,
        status="COMPLETED",
        input="Can a customer return opened boxes of floor tiles?",
        thread_id=str(uuid.uuid4()),
        is_showcase=showcase,
        input_tokens=900,
        output_tokens=40,
        iterations=2,
    )
    db.add(run)
    await db.flush()
    result = (
        {"insufficient": False, "sources": [{"n": 1}], "context": "| x"}
        if tool == "search_knowledge"
        else {"ticket": {"code": "TCK-0001"}, "duplicate": False}
    )
    db.add(
        ToolCall(
            organization_id=user.organization_id,
            agent_run_id=run.id,
            step=1,
            tool_name=tool,
            arguments={"query": "opened boxes"} if tool == "search_knowledge" else {"title": "t"},
            result=result,
            status=status,
            requires_approval=tool == "create_support_ticket",
            latency_ms=40,
        )
    )
    db.add(
        Message(
            conversation_id=conv.id,
            organization_id=user.organization_id,
            role="assistant",
            content=ANSWER,
            citations=[CITATION],
            agent_run_id=run.id,
        )
    )
    await db.commit()
    return run


@pytest.fixture
async def fast(app_settings: Settings) -> Any:
    app = create_app(app_settings)
    app.state.replay_pace = 0
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_showcase_replay_emits_recorded_events_without_llm(
    fast: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_llm(*_: Any, **__: Any) -> Any:
        raise AssertionError("replay must not call a model")

    monkeypatch.setattr(GuardedModel, "call", no_llm)
    demo = await seed_demo(db)
    run = await recorded(db, demo.admin)
    r = await fast.get(f"{SHOWCASE}/{run.id}/stream")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    names = [name for _, name, _ in events]
    assert names[:2] == ["replay", "run"]
    assert names.index("step") < names.index("step_result") < names.index("token")
    assert names[-3:] == ["citation", "usage", "done"]
    tokens = "".join(d["content"] for _, n, d in events if n == "token")
    assert tokens == ANSWER
    data = {n: d for _, n, d in events}
    assert data["run"]["code"] == "RUN-0007"
    assert data["step_result"]["result_preview"] == "1 source"
    assert data["citation"] == CITATION
    assert data["usage"]["input_tokens"] == 900
    assert data["done"]["status"] == "COMPLETED"
    assert await db.scalar(select(func.count()).select_from(LlmCall)) == 0


async def test_replay_rejects_non_showcase_and_never_asks_approval(
    fast: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    demo = await seed_demo(db)
    plain = await recorded(db, demo.admin, showcase=False)
    assert (await fast.get(f"{SHOWCASE}/{plain.id}/stream")).status_code == 404
    foreign = await recorded(db, org_a)  # flagged, but not in the demo org
    assert (await fast.get(f"{SHOWCASE}/{foreign.id}/stream")).status_code == 404
    assert (await fast.get(f"{SHOWCASE}/{uuid.uuid4()}/stream")).status_code == 404
    await db.delete(plain)
    await db.commit()
    write = await recorded(db, demo.admin, tool="create_support_ticket", status="SUCCEEDED")
    r = await fast.get(f"{SHOWCASE}/{write.id}/stream")
    names = [name for _, name, _ in parse_sse(r.text)]
    assert "approval_required" not in names and "step_result" in names


async def test_showcase_list_public_in_demo_mode_only(
    app_settings: Settings, db: AsyncSession, client: AsyncClient
) -> None:
    demo = await seed_demo(db)
    run = await recorded(db, demo.admin)
    r = await client.get(SHOWCASE)
    assert r.status_code == 200, r.text
    assert r.json()["items"] == [
        {
            "id": str(run.id),
            "code": "RUN-0007",
            "input": run.input,
            "recorded_at": r.json()["items"][0]["recorded_at"],
            "tools": ["search_knowledge"],
        }
    ]
    off = app_settings.model_copy(update={"demo_mode": False})
    async with AsyncClient(
        transport=ASGITransport(app=create_app(off)), base_url="http://test"
    ) as c:
        assert (await c.get(SHOWCASE)).status_code == 404
        assert (await c.get(f"{SHOWCASE}/{run.id}/stream")).status_code == 404


async def test_recorder_approves_the_write_and_marks_three_showcase_runs(
    db: AsyncSession, app_settings: Settings
) -> None:
    demo = await seed_demo(db)
    await seed_business_data(db, demo.org.id)
    await seed_demo_documents(db, demo)
    slots = [ModelSlot("fake", "fake", FakeChatModel())]
    runs = await record(maker_for(db), app_settings, slots, demo.org.id, demo.admin.id)
    assert len(runs) == len(SHOWCASE_PROMPTS) == 3
    stored = list(await db.scalars(select(AgentRun).where(AgentRun.is_showcase.is_(True))))
    assert {r.input for r in stored} == set(SHOWCASE_PROMPTS)
    assert {r.status for r in stored} == {"COMPLETED"}
    approved = select(ToolCall).where(ToolCall.decision_note == "Approved for the recording")
    assert (await db.scalar(approved)) is not None
    assert await db.scalar(select(func.count()).select_from(SupportTicket)) == 1
    await record(maker_for(db), app_settings, slots, demo.org.id, demo.admin.id)
    showcase = select(func.count()).where(AgentRun.is_showcase.is_(True))
    assert await db.scalar(showcase) == 3  # a new recording replaces the last one


async def test_a_failed_showcase_run_is_never_replayed(
    app_settings: Settings, db: AsyncSession, client: AsyncClient, fast: Any
) -> None:
    demo = await seed_demo(db)
    run = await recorded(db, demo.admin)
    run.status = "FAILED"
    await db.commit()
    assert (await client.get(SHOWCASE)).json()["items"] == []
    assert (await client.get(f"{SHOWCASE}/{run.id}/stream")).status_code == 404


async def test_a_failed_recording_keeps_the_previous_showcase(
    db: AsyncSession, app_settings: Settings
) -> None:
    from tests.test_llm import RateLimitedModel

    demo = await seed_demo(db)
    await seed_business_data(db, demo.org.id)
    await seed_demo_documents(db, demo)
    good = [ModelSlot("fake", "fake", FakeChatModel())]
    await record(maker_for(db), app_settings, good, demo.org.id, demo.admin.id)
    flagged = select(AgentRun.id).where(AgentRun.is_showcase.is_(True))
    before = set(await db.scalars(flagged))
    bad = [ModelSlot("fake", "limited", RateLimitedModel())]
    runs = await record(maker_for(db), app_settings, bad, demo.org.id, demo.admin.id)
    assert {r.status for r in runs} != {"COMPLETED"}
    db.expire_all()
    assert set(await db.scalars(flagged)) == before
