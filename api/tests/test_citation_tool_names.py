"""Bracketed tool names are not left in an answer as pseudo-citations (brief §9 M4)."""

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.infrastructure.llm.fake import FakeChatModel
from app.modules.agent.events import Event
from app.modules.auth.models import User
from app.modules.conversations.models import Message
from app.modules.rag.citations import validate_citations
from app.modules.tools.registry import REGISTRY
from tests.test_agent import run
from tests.test_rag import item

TOOL_NAMES = sorted(REGISTRY)


def test_registry_has_the_expected_tools() -> None:
    # Guards the parametrised cases below from silently running over an empty registry.
    assert {"search_knowledge", "lookup_product", "get_order_status"} <= set(TOOL_NAMES)


def test_bracketed_tool_name_is_removed_with_leading_space() -> None:
    answer, citations, dropped = validate_citations("Order shipped [get_order_status].", [])
    assert answer == "Order shipped."
    assert citations == [] and dropped == 0

    answer, _, _ = validate_citations("Tiles are in stock (lookup_product).", [])
    assert answer == "Tiles are in stock."

    answer, _, _ = validate_citations("Policy says so [ search_knowledge ].", [])
    assert answer == "Policy says so."

    for name in TOOL_NAMES:
        for opening, closing in (("[", "]"), ("(", ")")):
            text = f"Done {opening}{name}{closing}."
            out, cites, n = validate_citations(text, [])
            assert out == "Done.", text
            assert cites == [] and n == 0


def test_tool_name_in_plain_prose_is_unchanged() -> None:
    text = "I used get_order_status to check."
    answer, citations, dropped = validate_citations(text, [])
    assert answer == text
    assert citations == [] and dropped == 0


@pytest.mark.parametrize(
    "text",
    [
        "Keep this [note].",
        "As said (see above).",
        "Checked [get_order_status today].",
        "Never [delete_everything].",
        "Odd [xget_order_status].",
        "Odd [get_order_statusx].",
    ],
)
def test_unknown_or_non_alone_bracketed_words_unchanged(text: str) -> None:
    answer, citations, dropped = validate_citations(text, [])
    assert answer == text
    assert citations == [] and dropped == 0


def test_valid_doc_citations_and_counts_unchanged() -> None:
    retrieved = [item("DOC-02", 4)]
    with_tool = "Yes (DOC-2 p 4). Not this [DOC-09]. Searched [search_knowledge]."
    without_tool = "Yes (DOC-2 p 4). Not this [DOC-09]. Searched."
    answer, citations, dropped = validate_citations(with_tool, retrieved)
    base_answer, base_citations, base_dropped = validate_citations(without_tool, retrieved)
    assert answer == "Yes [DOC-02 p.4]. Not this. Searched."
    assert answer == base_answer
    assert citations == base_citations
    assert [c.code for c in citations] == ["DOC-02 p.4"]
    assert dropped == base_dropped == 1


def test_pattern_covers_every_registered_tool() -> None:
    for name in REGISTRY:
        out, _, _ = validate_citations(f"x [{name}]", [])
        assert out == "x", name
        out, _, _ = validate_citations(f"x ({name.upper()})", [])
        assert out == "x", name


@pytest.fixture
def maker(db: AsyncSession) -> async_sessionmaker[AsyncSession]:
    assert db.bind is not None
    return async_sessionmaker(db.bind, expire_on_commit=False)  # type: ignore[arg-type]


def _shape(events: list[Event]) -> list[tuple[str, frozenset[str]]]:
    return [(e.name, frozenset(e.data)) for e in events if e.name != "token"]


@pytest.mark.anyio
async def test_agent_answer_drops_bracketed_tool_name(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    chat = FakeChatModel(script=[AIMessage("Not in the documents [search_knowledge].")])
    events, agent_run = await run(db, maker, org_a, app_settings, chat, "Anything?")
    assert agent_run.status == "COMPLETED"
    msg = await db.scalar(select(Message).where(Message.agent_run_id == agent_run.id))
    assert msg is not None and msg.role == "assistant"
    assert msg.content == "Not in the documents."
    assert "[search_knowledge]" not in msg.content
    assert msg.citations == []
    assert [e for e in events if e.name == "citation"] == []

    control = FakeChatModel(script=[AIMessage("Not in the documents.")])
    base_events, base_run = await run(db, maker, org_a, app_settings, control, "Anything?")
    assert base_run.status == "COMPLETED"
    assert _shape(events) == _shape(base_events)
    assert events[0].name == "run" and [e.name for e in events][-2:] == ["usage", "done"]
