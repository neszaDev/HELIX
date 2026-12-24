"""The history given to the agent fits a token budget (brief §9 M4, roadmap M-19)."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.business_data import seed_business_data
from app.core.config import Settings
from app.infrastructure.embeddings import count_tokens
from app.infrastructure.llm.factory import ModelSlot
from app.infrastructure.llm.fake import FakeChatModel
from app.main import create_app
from app.modules.auth.models import User
from app.modules.conversations import service as conversations
from app.modules.conversations.models import Conversation, Message
from tests.conftest import _client, signed_in
from tests.test_agent import call
from tests.test_chat_api import ask, new_conversation, parse_sse
from tests.test_rag import TILES, add_doc

pytestmark = pytest.mark.anyio

LONG = "The pump housing is rated for sixteen bar at forty degrees. " * 50  # ~600 tokens


async def add_turns(db: AsyncSession, user: User, conv_id: uuid.UUID, texts: list[str]) -> None:
    """Stored turns, alternating user and assistant, oldest first, with distinct timestamps."""
    start = datetime.now(UTC) - timedelta(hours=1)
    for i, text in enumerate(texts):
        db.add(
            Message(
                conversation_id=conv_id,
                organization_id=user.organization_id,
                role="user" if i % 2 == 0 else "assistant",
                content=text,
                citations=[],
                created_at=start + timedelta(seconds=i),
            )
        )
    await db.commit()


async def test_a_long_chat_still_answers(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    await seed_business_data(db, org_a.organization_id)
    await signed_in(client, org_a)
    conv = await new_conversation(client)
    await add_turns(db, org_a, uuid.UUID(conv), [LONG] * 10)
    r = await ask(client, conv, "Check ORD-1042")
    assert r.status_code == 200
    events = parse_sse(r.text)
    assert events[-1][1] == "done" and events[-1][2]["status"] == "COMPLETED", events[-1]


async def test_history_keeps_the_newest_turns_within_the_budget(
    db: AsyncSession, org_a: User
) -> None:
    conv = Conversation(organization_id=org_a.organization_id, user_id=org_a.id)
    db.add(conv)
    await db.commit()
    texts = [f"turn {i} " + LONG for i in range(10)]
    await add_turns(db, org_a, conv.id, texts)
    budget = 2 * count_tokens(texts[0]) + 10  # room for two turns, not three
    history = await conversations._history(db, conv.id, budget)
    assert [m.content for m in history] == texts[8:]
    assert isinstance(history[0], HumanMessage)
    assert sum(count_tokens(str(m.content)) for m in history) <= budget


async def test_history_never_starts_with_an_assistant_turn(db: AsyncSession, org_a: User) -> None:
    conv = Conversation(organization_id=org_a.organization_id, user_id=org_a.id)
    db.add(conv)
    await db.commit()
    texts = [f"turn {i} " + LONG for i in range(10)]
    await add_turns(db, org_a, conv.id, texts)
    budget = 3 * count_tokens(texts[0]) + 10  # three turns fit; the oldest would be an answer
    history = await conversations._history(db, conv.id, budget)
    assert [m.content for m in history] == texts[8:]


async def test_short_turns_keep_the_last_ten(db: AsyncSession, org_a: User) -> None:
    conv = Conversation(organization_id=org_a.organization_id, user_id=org_a.id)
    db.add(conv)
    await db.commit()
    texts = [f"short turn {i}" for i in range(12)]
    await add_turns(db, org_a, conv.id, texts)
    history = await conversations._history(db, conv.id, 1500)
    assert [m.content for m in history] == texts[2:]


async def test_a_turn_larger_than_the_budget_is_left_out(db: AsyncSession, org_a: User) -> None:
    conv = Conversation(organization_id=org_a.organization_id, user_id=org_a.id)
    db.add(conv)
    await db.commit()
    await add_turns(db, org_a, conv.id, ["short question", LONG])
    assert await conversations._history(db, conv.id, 100) == []


@pytest.fixture
async def loose_client(app_settings: Settings) -> AsyncIterator[AsyncClient]:
    """Every seeded chunk passes the similarity threshold, so a search returns the full top_k."""
    async for c in _client(
        create_app(app_settings.model_copy(update={"similarity_threshold": 0.0}))
    ):
        yield c


async def test_a_long_chat_answers_a_long_question_after_a_search(
    loose_client: AsyncClient, db: AsyncSession, org_a: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The case the default is sized for: full history, a ~4000-char question, top_k chunks."""
    page = (TILES + " ") * 18  # ~400 tokens, one chunk per page
    await add_doc(db, org_a.organization_id, 1, [page] * 6)
    script = [
        call("search_knowledge", {"query": "Can I return opened tiles?"}),
        AIMessage("Opened tiles can be returned within 30 days [DOC-01 p.1]."),
    ]
    chat = FakeChatModel(script=script)
    monkeypatch.setattr(conversations, "llm_slots", lambda _: [ModelSlot("fake", "fake", chat)])
    await signed_in(loose_client, org_a)
    conv = await new_conversation(loose_client)
    await add_turns(db, org_a, uuid.UUID(conv), [LONG] * 10)
    question = ("Can I return opened boxes of floor tiles? " * 95)[:4000]
    r = await ask(loose_client, conv, question)
    assert r.status_code == 200, r.text
    events = parse_sse(r.text)
    assert "step_result" in [n for _, n, _ in events]  # the search ran
    assert events[-1][1] == "done" and events[-1][2]["status"] == "COMPLETED", events[-1]


def test_a_negative_history_budget_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, agent_history_tokens=-1)
