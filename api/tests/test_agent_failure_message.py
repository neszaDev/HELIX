"""A run that ends in run_timeout or internal_error stores an assistant reply (brief §9 M4)."""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.deps import AuthContext
from app.infrastructure.llm.factory import ModelSlot
from app.infrastructure.llm.fake import FakeChatModel
from app.infrastructure.llm.guarded import GuardedModel
from app.main import create_app
from app.modules.agent.models import AgentRun
from app.modules.agent.service import AgentDeps, _fail
from app.modules.auth.models import User
from app.modules.conversations import service as conversations
from app.modules.conversations.models import Conversation, Message
from tests.conftest import signed_in
from tests.test_agent import Hangs, run
from tests.test_chat_api import API, ask, new_conversation, parse_sse

pytestmark = pytest.mark.anyio

TIMEOUT_TEXT = "The run took too long and was stopped."
FAILED_TEXT = "The run failed. Try again."


def problem(code: str, detail: str) -> dict[str, Any]:
    """The SSE error payload as it is today: it must not change."""
    return {
        "type": "about:blank",
        "title": "Agent run failed",
        "status": 500,
        "code": code,
        "detail": detail,
    }


class Explodes(FakeChatModel):
    """An unexpected (non-quota, non-connection) error from the model."""

    async def _astream(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("unexpected failure")
        yield  # pragma: no cover


@pytest.fixture
def maker(db: AsyncSession) -> async_sessionmaker[AsyncSession]:
    assert db.bind is not None
    return async_sessionmaker(db.bind, expire_on_commit=False)  # type: ignore[arg-type]


async def run_messages(db: AsyncSession, run_id: uuid.UUID) -> list[Message]:
    stmt = (
        select(Message)
        .where(Message.agent_run_id == run_id)
        .order_by(Message.created_at, Message.role.desc())
    )
    return list(await db.scalars(stmt))


async def assistant_messages(db: AsyncSession, run_id: uuid.UUID) -> list[Message]:
    stmt = select(Message).where(Message.agent_run_id == run_id, Message.role == "assistant")
    return list(await db.scalars(stmt))


async def test_run_timeout_stores_assistant_message(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    s = app_settings.model_copy(update={"run_timeout_s": 1})
    events, agent_run = await run(db, maker, org_a, s, Hangs(), "anything")
    assert (agent_run.status, agent_run.error_code) == ("FAILED", "run_timeout")
    assert events[-1].name == "error"
    assert events[-1].data == problem("run_timeout", TIMEOUT_TEXT)
    replies = await assistant_messages(db, agent_run.id)
    assert len(replies) == 1
    reply = replies[0]
    assert reply.content == TIMEOUT_TEXT
    assert reply.citations == []
    assert reply.agent_run_id == agent_run.id
    assert reply.conversation_id == agent_run.conversation_id
    assert reply.organization_id == org_a.organization_id


async def test_internal_error_stores_assistant_message(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    events, agent_run = await run(db, maker, org_a, app_settings, Explodes(), "anything")
    assert (agent_run.status, agent_run.error_code) == ("FAILED", "internal_error")
    assert events[-1].name == "error"
    assert events[-1].data == problem("internal_error", FAILED_TEXT)
    replies = await assistant_messages(db, agent_run.id)
    assert len(replies) == 1
    reply = replies[0]
    assert reply.content == FAILED_TEXT
    assert reply.citations == []
    assert reply.agent_run_id == agent_run.id
    assert reply.conversation_id == agent_run.conversation_id
    assert reply.organization_id == org_a.organization_id


async def test_interrupted_run_stores_no_message(
    client: AsyncClient, db: AsyncSession, org_a: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(conversations, "llm_slots", lambda _: [ModelSlot("fake", "fake", Hangs())])
    conv = Conversation(organization_id=org_a.organization_id, user_id=org_a.id)
    db.add(conv)
    await db.commit()
    auth = AuthContext(org_a.id, org_a.organization_id, "ADMIN", False, uuid.uuid4())
    app_state = client._transport.app.state  # type: ignore[attr-defined]
    task, _ = await conversations.post_message(db, app_state, auth, conv.id, "hi", "r1")
    await asyncio.sleep(0.5)
    await conversations.shutdown_runs(grace_s=0)
    assert task.done()
    agent_run = await db.scalar(select(AgentRun).where(AgentRun.conversation_id == conv.id))
    assert agent_run is not None
    await db.refresh(agent_run)
    assert (agent_run.status, agent_run.error_code) == ("FAILED", "interrupted")
    msgs = await run_messages(db, agent_run.id)
    assert [(m.role, m.content) for m in msgs] == [("user", "hi")]


@pytest.fixture
async def timeout_client(app_settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(app_settings.model_copy(update={"run_timeout_s": 1}))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_failure_message_listed_in_conversation_and_run_detail(
    timeout_client: AsyncClient,
    org_a: User,
    org_b: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(conversations, "llm_slots", lambda _: [ModelSlot("fake", "fake", Hangs())])
    client = await signed_in(timeout_client, org_a)
    conv = await new_conversation(client)
    r = await ask(client, conv, "Where is my order?")
    assert r.status_code == 200
    events = parse_sse(r.text)
    run_id = events[0][2]["run_id"]
    assert events[-1][1] == "error" and events[-1][2] == problem("run_timeout", TIMEOUT_TEXT)

    listed = await client.get(f"{API}/conversations/{conv}/messages")
    assert listed.status_code == 200
    messages = listed.json()
    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", "Where is my order?"),
        ("assistant", TIMEOUT_TEXT),
    ]
    assert messages[1]["agent_run_id"] == run_id
    assert messages[1]["citations"] == []

    detail = await client.get(f"{API}/agent/runs/{run_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "FAILED" and body["error_code"] == "run_timeout"
    assert [(m["role"], m["content"]) for m in body["messages"]] == [
        ("user", "Where is my order?"),
        ("assistant", TIMEOUT_TEXT),
    ]

    client.cookies.clear()
    await signed_in(client, org_b)
    for other in (
        await client.get(f"{API}/conversations/{conv}/messages"),
        await client.get(f"{API}/agent/runs/{run_id}"),
    ):
        assert other.status_code == 404 and other.json()["code"] == "not_found"


async def test_failure_after_the_answer_is_stored_keeps_one_reply(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    """finalize committed the answer, then the run failed before the stream ended."""
    chat = FakeChatModel(script=[AIMessage("Here is the answer.")])
    _, agent_run = await run(db, maker, org_a, app_settings, chat, "anything")
    assert agent_run.status == "COMPLETED"
    auth = AuthContext(org_a.id, org_a.organization_id, "EMPLOYEE", False, uuid.uuid4())
    guarded = GuardedModel(
        [ModelSlot("fake", "fake", chat)], maker, org_a.organization_id, agent_run.id, app_settings
    )
    deps = AgentDeps(auth, maker, app_settings, agent_run.id, guarded, time.perf_counter())
    await _fail(deps, "internal_error", FAILED_TEXT)
    await db.refresh(agent_run)
    assert (agent_run.status, agent_run.error_code) == ("FAILED", "internal_error")
    replies = await assistant_messages(db, agent_run.id)
    assert [r.content for r in replies] == ["Here is the answer."]
