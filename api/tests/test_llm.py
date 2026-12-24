from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import Field, SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.infrastructure.llm.breaker import LlmBreaker
from app.infrastructure.llm.factory import ModelSlot, build_slots
from app.infrastructure.llm.fake import FakeChatModel
from app.infrastructure.llm.guarded import (
    GuardedModel,
    QuotaExceeded,
    ToolCallRejected,
    any_slot_available,
)
from app.modules.agent.models import LlmCall
from app.modules.auth.models import User
from app.modules.tools.registry import REGISTRY

pytestmark = pytest.mark.anyio
SECRET_PROMPT = "the customer's secret question"


class Provider429(Exception):
    """Shaped like the Groq SDK's RateLimitError."""

    status_code = 429

    def __init__(self, retry_after: str | None) -> None:
        super().__init__("rate limited")
        self.response = type(
            "R", (), {"headers": {"retry-after": retry_after} if retry_after else {}}
        )()


class RateLimitedModel(FakeChatModel):
    retry_after: str | None = "30"

    async def _agenerate(self, *args: Any, **kwargs: Any) -> Any:
        raise Provider429(self.retry_after)

    async def _astream(self, *args: Any, **kwargs: Any) -> Any:
        raise Provider429(self.retry_after)
        yield  # pragma: no cover


def slot(name: str, chat: FakeChatModel) -> ModelSlot:
    return ModelSlot("fake", name, chat)


@pytest.fixture
def maker(db: AsyncSession) -> async_sessionmaker[AsyncSession]:
    assert db.bind is not None
    return async_sessionmaker(db.bind, expire_on_commit=False)  # type: ignore[arg-type]


def guarded(
    slots: list[ModelSlot], maker: async_sessionmaker[AsyncSession], user: User, s: Settings
) -> GuardedModel:
    return GuardedModel(slots, maker, user.organization_id, None, s, request_id="req-1")


async def collect(g: GuardedModel, text: str = SECRET_PROMPT) -> tuple[AIMessage, ModelSlot, str]:
    tokens: list[str] = []

    async def on_token(t: str) -> None:
        tokens.append(t)

    msg, used = await g.call([HumanMessage(text)], list(REGISTRY.values()), on_token)
    return msg, used, "".join(tokens)


async def test_fake_model_scripted_and_rule_modes() -> None:
    scripted = FakeChatModel(script=[AIMessage("Hello there")])
    chunks = [c async for c in scripted.astream([HumanMessage("hi")])]
    assert "".join(str(c.content) for c in chunks) == "Hello there"
    total = chunks[0]
    for c in chunks[1:]:
        total = total + c
    assert total.usage_metadata is not None and total.usage_metadata["output_tokens"] > 0

    rules = FakeChatModel()
    order = await rules.ainvoke([HumanMessage("Check ORD-1042 please")])
    assert order.tool_calls[0]["name"] == "get_order_status"
    assert order.tool_calls[0]["args"] == {"order_number": "ORD-1042"}
    policy = await rules.ainvoke([HumanMessage("Can I return opened tiles?")])
    assert policy.tool_calls[0]["name"] == "search_knowledge"
    assert policy.tool_calls[0]["args"] == {"query": "Can I return opened tiles?"}
    tool_result = '{"insufficient": false, "sources": [{"n": 1, "code": "DOC-01 p.2"}]}'
    answer = await rules.ainvoke(
        [
            HumanMessage("Can I return opened tiles?"),
            policy,
            ToolMessage(tool_result, tool_call_id=policy.tool_calls[0]["id"]),
        ]
    )
    assert not answer.tool_calls and "[DOC-01 p.2]" in str(answer.content)
    empty = '{"insufficient": true, "sources": [], "context": ""}'
    none = await rules.ainvoke(
        [HumanMessage("Who won?"), policy, ToolMessage(empty, tool_call_id="x")]
    )
    assert "not in the knowledge base" in str(none.content).lower()


async def test_breaker_opens_on_429_and_rotates_model(
    maker: async_sessionmaker[AsyncSession], db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    g = guarded(
        [slot("m1", RateLimitedModel()), slot("m2", FakeChatModel(script=[AIMessage("ok")] * 2))],
        maker,
        org_a,
        app_settings,
    )
    msg, used, streamed = await collect(g)
    assert (msg.content, used.model, streamed) == ("ok", "m2", "ok")
    breaker = await db.scalar(select(LlmBreaker).where(LlmBreaker.model == "m1"))
    assert breaker is not None
    expected = datetime.now(UTC) + timedelta(seconds=30)
    assert abs((breaker.open_until - expected).total_seconds()) < 5
    rows = list(await db.scalars(select(LlmCall).order_by(LlmCall.created_at)))
    assert [(r.model, r.status) for r in rows] == [("m1", "QUOTA"), ("m2", "OK")]
    await collect(g)  # m1 is open: skipped without a call
    assert len(list(await db.scalars(select(LlmCall)))) == 3


async def test_breaker_without_retry_after_opens_until_next_utc_day(
    maker: async_sessionmaker[AsyncSession], db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    g = guarded(
        [
            slot("m1", RateLimitedModel(retry_after=None)),
            slot("m2", FakeChatModel(script=[AIMessage("ok")])),
        ],
        maker,
        org_a,
        app_settings,
    )
    await collect(g)
    breaker = await db.scalar(select(LlmBreaker).where(LlmBreaker.model == "m1"))
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).date()
    assert breaker is not None and breaker.open_until == datetime(
        tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=UTC
    )


async def test_all_models_exhausted_returns_quota_exceeded(
    maker: async_sessionmaker[AsyncSession], db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    slots = [slot("m1", RateLimitedModel()), slot("m2", RateLimitedModel())]
    with pytest.raises(QuotaExceeded):
        await collect(guarded(slots, maker, org_a, app_settings))
    assert await any_slot_available(db, slots) is False
    capped = app_settings.model_copy(update={"global_llm_calls_per_day": 0})
    fresh = [slot("m3", FakeChatModel(script=[AIMessage("never")]))]
    with pytest.raises(QuotaExceeded):
        await collect(guarded(fresh, maker, org_a, capped))


async def test_llm_calls_recorded_without_content(
    maker: async_sessionmaker[AsyncSession], db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    g = guarded(
        [slot("m1", FakeChatModel(script=[AIMessage("the private answer")]))],
        maker,
        org_a,
        app_settings,
    )
    await collect(g)
    row = await db.scalar(select(LlmCall))
    assert row is not None and row.status == "OK" and row.purpose == "agent"
    assert row.request_id == "req-1" and row.output_tokens > 0 and row.latency_ms >= 0
    values = [str(getattr(row, c.key)) for c in LlmCall.__table__.columns]
    assert not any("secret" in v or "private" in v for v in values)


def test_factory_groq_requires_key_and_never_builds_paid_provider(app_settings: Settings) -> None:
    assert [(s.provider, type(s.chat)) for s in build_slots(app_settings)] == [
        ("fake", FakeChatModel)
    ]
    groq = app_settings.model_copy(
        update={"llm_provider": "groq", "llm_model": "a", "llm_fallback_models": "b, c"}
    )
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        build_slots(groq)
    keyed = groq.model_copy(update={"groq_api_key": SecretStr("gsk_test")})
    assert [s.model for s in build_slots(keyed)] == ["a", "b", "c"]
    ollama = app_settings.model_copy(update={"llm_provider": "ollama", "llm_model": "qwen3:4b"})
    assert [(s.provider, s.model) for s in build_slots(ollama)] == [("ollama", "qwen3:4b")]
    for paid in ("openai", "anthropic", ""):
        with pytest.raises(ValueError):
            build_slots(app_settings.model_copy(update={"llm_provider": paid}))


async def test_fake_rule_proposes_ticket() -> None:
    model = FakeChatModel()
    reply = await model.ainvoke([HumanMessage("Raise an urgent ticket: ORD-1042 arrived damaged")])
    [proposal] = reply.tool_calls
    assert proposal["name"] == "create_support_ticket"
    assert proposal["args"] == {
        "title": "Customer issue on ORD-1042",
        "description": "Raise an urgent ticket: ORD-1042 arrived damaged",
        "category": "DAMAGED",
        "priority": "URGENT",
        "order_number": "ORD-1042",
    }


class ToolUseFailed(Exception):
    """Shaped like the groq SDK's streaming APIError for a tool call the provider rejected."""

    def __init__(self) -> None:
        msg = "Tool call validation failed: parameters for tool lookup_product did not match schema"
        super().__init__(msg)
        self.body = {"message": msg, "type": "invalid_request_error", "code": "tool_use_failed"}


class RejectsToolCalls(FakeChatModel):
    rejections: int = 1
    seen: list[Any] = Field(default_factory=list)

    async def _astream(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        self.seen.append(list(messages))
        if self.rejections:
            self.rejections -= 1
            raise ToolUseFailed()
        async for chunk in super()._astream(messages, *args, **kwargs):
            yield chunk


async def test_a_rejected_tool_call_is_retried_once_with_the_reason(
    maker: async_sessionmaker[AsyncSession], db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    chat = RejectsToolCalls(script=[AIMessage("fixed")])
    msg, used, _ = await collect(guarded([slot("m1", chat)], maker, org_a, app_settings))
    assert (msg.content, used.model) == ("fixed", "m1")
    first, retry = chat.seen
    assert len(first) == 1 and retry[:1] == first
    assert "did not match schema" in str(retry[-1].content)
    rows = list(await db.scalars(select(LlmCall).order_by(LlmCall.created_at)))
    assert [(r.status, r.error_code) for r in rows] == [("ERROR", "tool_use_failed"), ("OK", None)]


async def test_a_tool_call_rejected_twice_still_fails_the_call(
    maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    chat = RejectsToolCalls(script=[AIMessage("never")], rejections=2)
    with pytest.raises(ToolCallRejected):
        await collect(guarded([slot("m1", chat)], maker, org_a, app_settings))
    assert len(chat.seen) == 2


class APIConnectionError(Exception):
    """Named like the groq and openai SDKs' error for a dropped or refused connection."""


class APITimeoutError(APIConnectionError):
    """The SDKs' timeout subclasses the connection error; a timeout is not retried."""


class DropsConnection(FakeChatModel):
    drops: int = 1
    error: type[Exception] = APIConnectionError
    calls: int = 0

    async def _astream(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        if self.drops:
            self.drops -= 1
            raise self.error("Connection error.")
        async for chunk in super()._astream(messages, *args, **kwargs):
            yield chunk


async def test_a_dropped_connection_is_retried_once(
    maker: async_sessionmaker[AsyncSession], db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    chat = DropsConnection(script=[AIMessage("back")])
    msg, used, _ = await collect(guarded([slot("m1", chat)], maker, org_a, app_settings))
    assert (msg.content, used.model, chat.calls) == ("back", "m1", 2)
    rows = list(await db.scalars(select(LlmCall).order_by(LlmCall.created_at)))
    assert [(r.status, r.error_code) for r in rows] == [
        ("ERROR", "APIConnectionError"),
        ("OK", None),
    ]


async def test_a_second_drop_or_a_timeout_still_fails_the_call(
    maker: async_sessionmaker[AsyncSession], org_a: User, app_settings: Settings
) -> None:
    twice = DropsConnection(script=[AIMessage("never")], drops=2)
    with pytest.raises(APIConnectionError):
        await collect(guarded([slot("m1", twice)], maker, org_a, app_settings))
    assert twice.calls == 2
    slow = DropsConnection(script=[AIMessage("never")], error=APITimeoutError)
    with pytest.raises(APITimeoutError):
        await collect(guarded([slot("m1", slow)], maker, org_a, app_settings))
    assert slow.calls == 1


# Brief §9 M4: a fractional Retry-After fell through to the next UTC midnight.
@pytest.mark.parametrize(
    ("header", "seconds"),
    [("7", 7), ("2.5", 3), (" 0.2 ", 1), ("Wed, 24 Dec 2026 12:00:30 GMT", 30)],
)
def test_open_until_honours_every_retry_after_form(header: str, seconds: int) -> None:
    from app.infrastructure.llm.breaker import open_until

    now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)
    assert open_until(header, now) == now + timedelta(seconds=seconds)


@pytest.mark.parametrize("header", [None, "", "soon", "-5", "nan", "inf"])
def test_open_until_without_a_usable_retry_after_waits_for_midnight(header: str | None) -> None:
    from app.infrastructure.llm.breaker import open_until

    now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)
    assert open_until(header, now) == datetime(2026, 12, 25, tzinfo=UTC)


class RateLimitedMidStream(FakeChatModel):
    async def _astream(self, *args: Any, **kwargs: Any) -> Any:
        async for chunk in super()._astream(*args, **kwargs):
            yield chunk
            raise Provider429("30")


# Brief §9 M4: a 429 after tokens had streamed failed the call but never tripped the breaker,
# so every following request hit the same rate-limited model again.
async def test_a_429_after_tokens_fails_the_call_and_still_opens_the_breaker(
    maker: async_sessionmaker[AsyncSession], db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    g = guarded(
        [slot("m1", RateLimitedMidStream(script=[AIMessage("partial answer")]))],
        maker,
        org_a,
        app_settings,
    )
    with pytest.raises(Provider429):
        await collect(g)
    breaker = await db.scalar(select(LlmBreaker).where(LlmBreaker.model == "m1"))
    assert breaker is not None
    expected = datetime.now(UTC) + timedelta(seconds=30)
    assert abs((breaker.open_until - expected).total_seconds()) < 5


# Review R-M1: a huge Retry-After raised OverflowError (the breaker never tripped), and a
# far-future date shut the model out for centuries. Anything over a week waits for midnight.
@pytest.mark.parametrize(
    "header", ["1e12", "300000000000", "1e300", "Fri, 31 Dec 9999 23:59:59 GMT", "8d", "700000"]
)
def test_open_until_caps_absurd_retry_after_at_midnight(header: str) -> None:
    from app.infrastructure.llm.breaker import open_until

    now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)
    assert open_until(header, now) == datetime(2026, 12, 25, tzinfo=UTC)


def test_open_until_treats_a_past_or_zoneless_date_as_retry_now() -> None:
    from app.infrastructure.llm.breaker import open_until

    now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)
    assert open_until("Wed, 24 Dec 2026 11:59:58 GMT", now) == now
    assert open_until("Wed, 24 Dec 2026 12:00:10 -0000", now) == now + timedelta(seconds=10)
