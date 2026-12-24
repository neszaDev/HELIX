import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from sqlalchemy import ColumnElement, exists, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import AuthContext
from app.core.errors import ApiError
from app.core.pagination import decode_cursor, encode_cursor
from app.core.ratelimit import hit
from app.infrastructure.embeddings import count_tokens
from app.infrastructure.llm.factory import ModelSlot, build_slots
from app.infrastructure.llm.guarded import GuardedModel, any_slot_available
from app.modules.agent.events import Event
from app.modules.agent.models import AgentRun
from app.modules.agent.service import AgentDeps, create_run, run_agent
from app.modules.conversations.models import Conversation, Message

HISTORY = 10  # prior user/assistant messages given to the agent
_RUNS: set["asyncio.Task[None]"] = set()  # strong refs: a run outlives its SSE response


def owned(auth: AuthContext) -> list[ColumnElement[bool]]:
    """The caller's conversations; for the shared demo user, only this visitor's session."""
    where = [Conversation.organization_id == auth.org_id, Conversation.user_id == auth.user_id]
    if auth.is_demo:
        where.append(Conversation.session_id == auth.session_id)
    return where


def limit_key(auth: AuthContext) -> str:
    """Per-visitor limits: demo visitors share a user id, so they are keyed by session."""
    return f"session:{auth.session_id}" if auth.is_demo else f"user:{auth.user_id}"


async def get_own(db: AsyncSession, auth: AuthContext, conv_id: uuid.UUID) -> Conversation:
    conv = await db.scalar(select(Conversation).where(Conversation.id == conv_id, *owned(auth)))
    if conv is None:
        raise ApiError(404, "not_found", "Conversation not found.")
    return conv


async def list_own(
    db: AsyncSession, auth: AuthContext, cursor: str | None, limit: int
) -> tuple[list[Conversation], str | None]:
    stmt = select(Conversation).where(*owned(auth))
    if cursor:
        stmt = stmt.where(tuple_(Conversation.updated_at, Conversation.id) < decode_cursor(cursor))
    order = (Conversation.updated_at.desc(), Conversation.id.desc())
    rows = list(await db.scalars(stmt.order_by(*order).limit(limit + 1)))
    more, rows = len(rows) > limit, rows[:limit]
    return rows, encode_cursor(rows[-1].updated_at, rows[-1].id) if more else None


async def messages(db: AsyncSession, conv_id: uuid.UUID) -> list[Message]:
    stmt = select(Message).where(Message.conversation_id == conv_id)
    return list(await db.scalars(stmt.order_by(Message.created_at, Message.id)))


def llm_slots(app_state: Any) -> list[ModelSlot]:
    slots: list[ModelSlot] | None = getattr(app_state, "llm_slots", None)
    if slots is None:
        slots = app_state.llm_slots = build_slots(app_state.settings)
    return slots


async def _history(db: AsyncSession, conv_id: uuid.UUID, budget: int) -> list[BaseMessage]:
    """The newest turns (at most HISTORY) whose tokens fit the budget, starting on a user turn."""
    stmt = (
        select(Message)
        .where(Message.conversation_id == conv_id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(HISTORY)
    )
    kept: list[Message] = []
    for m in await db.scalars(stmt):
        budget -= count_tokens(m.content)
        if budget < 0:
            break
        kept.append(m)
    while kept and kept[-1].role != "user":  # the oldest kept turn must be a question
        kept.pop()
    rows = reversed(kept)
    return [HumanMessage(m.content) if m.role == "user" else AIMessage(m.content) for m in rows]


async def _drive(events: AsyncIterator[Event], queue: "asyncio.Queue[Event | None]") -> None:
    try:
        async for event in events:
            queue.put_nowait(event)
    finally:
        queue.put_nowait(None)


def spawn(
    events: AsyncIterator[Event],
) -> tuple["asyncio.Task[None]", "asyncio.Queue[Event | None]"]:
    """Run an agent stream in its own task: it outlives the SSE response that reads the queue."""
    queue: asyncio.Queue[Event | None] = asyncio.Queue()
    task = asyncio.create_task(_drive(events, queue))
    _RUNS.add(task)
    task.add_done_callback(_RUNS.discard)
    return task, queue


async def post_message(
    db: AsyncSession,
    app_state: Any,
    auth: AuthContext,
    conv_id: uuid.UUID,
    text: str,
    request_id: str,
) -> tuple["asyncio.Task[None]", "asyncio.Queue[Event | None]"]:
    """Check limits, store the user message, create the run and start it in its own task."""
    settings = app_state.settings
    conv = await get_own(db, auth, conv_id)
    await hit(db, f"{limit_key(auth)}:chat:min", timedelta(minutes=1), 6)
    daily = settings.demo_quota_runs_per_day if auth.is_demo else settings.quota_runs_per_day
    await hit(db, f"{limit_key(auth)}:runs:day", timedelta(days=1), daily)
    slots = llm_slots(app_state)
    if not await any_slot_available(db, slots):
        replay = bool(await db.scalar(select(exists().where(AgentRun.is_showcase.is_(True)))))
        raise ApiError(
            429,
            "quota_exceeded",
            "The free model quota is used up for now. Try again later.",
            extra={"replay_available": replay},
        )
    history = await _history(db, conv.id, settings.agent_history_tokens)
    run = await create_run(db, auth, conv.id, text)
    db.add(
        Message(
            conversation_id=conv.id,
            organization_id=auth.org_id,
            role="user",
            content=text,
            agent_run_id=run.id,
        )
    )
    await db.commit()
    guarded = GuardedModel(slots, app_state.sessionmaker, auth.org_id, run.id, settings, request_id)
    deps = AgentDeps(auth, app_state.sessionmaker, settings, run.id, guarded, time.perf_counter())
    return spawn(run_agent(deps, conv.id, history, text))


async def shutdown_runs(grace_s: float) -> None:
    """On shutdown: let live runs finish briefly, then cancel them (they mark themselves FAILED)."""
    if not _RUNS:
        return
    _, pending = await asyncio.wait(set(_RUNS), timeout=grace_s)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
