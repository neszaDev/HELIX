import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.deps import AuthContext
from app.infrastructure.llm.guarded import GuardedModel
from app.modules.agent.events import Event
from app.modules.agent.models import AgentRun
from app.modules.agent.nodes import usage
from app.modules.agent.prompts import SYSTEM
from app.modules.agent.state import AgentState
from app.modules.agent.summary import summarise
from app.modules.auth.models import Organization
from app.modules.conversations.models import Conversation, Message

log = logging.getLogger("helix.agent")


@dataclass(frozen=True, slots=True)
class AgentDeps:
    """LangGraph runtime context: everything a node needs, none of it model-editable."""

    auth: AuthContext
    sessionmaker: async_sessionmaker[AsyncSession]
    settings: Settings
    run_id: uuid.UUID
    guarded: GuardedModel
    started: float  # perf_counter at run start


def run_code(number: int) -> str:
    return f"RUN-{number:04d}"


async def create_run(
    db: AsyncSession, auth: AuthContext, conversation_id: uuid.UUID, text: str
) -> AgentRun:
    # The org row lock serialises numbering, so concurrent runs never share a RUN code.
    number = await db.scalar(
        update(Organization)
        .where(Organization.id == auth.org_id)
        .values(last_run_number=Organization.last_run_number + 1)
        .returning(Organization.last_run_number)
    )
    assert number is not None
    run_id = uuid.uuid4()
    run = AgentRun(
        id=run_id,
        organization_id=auth.org_id,
        conversation_id=conversation_id,
        user_id=auth.user_id,
        run_number=number,
        status="RUNNING",
        input=text,
        thread_id=str(run_id),
    )
    db.add(run)
    await db.commit()
    return run


def checkpointer(settings: Settings) -> Any:
    """One connection per stream segment: nothing held open between requests (serverless)."""
    dsn = make_url(settings.database_url).set(drivername="postgresql")
    return AsyncPostgresSaver.from_conn_string(dsn.render_as_string(hide_password=False))


def visible_runs(ctx: AuthContext) -> list[ColumnElement[bool]]:
    """Admins see the org's runs; employees only their own; a demo visitor only their session's."""
    where = [AgentRun.organization_id == ctx.org_id]
    if ctx.is_demo:  # the shared demo user: only this visitor's session, whatever the role
        mine = select(Conversation.id).where(Conversation.session_id == ctx.session_id)
        where.append(AgentRun.conversation_id.in_(mine))
    elif ctx.role != "ADMIN":
        where.append(AgentRun.user_id == ctx.user_id)
    return where


def _problem(code: str, detail: str) -> dict[str, Any]:
    return {
        "type": "about:blank",
        "title": "Agent run failed",
        "status": 500,
        "code": code,
        "detail": detail,
    }


async def forget_checkpoints(settings: Settings, thread_ids: list[str]) -> None:
    """Drop ended runs' checkpoints: they hold the prompt, history and retrieved document text."""
    if thread_ids:
        async with checkpointer(settings) as saver:
            for thread_id in thread_ids:
                await saver.adelete_thread(thread_id)


TIMEOUT_REPLY = "The run took too long and was stopped."
FAILED_REPLY = "The run failed. Try again."


async def _fail(deps: AgentDeps, code: str, reply: str | None = None) -> None:
    """Mark the run FAILED; with a reply, store it as the run's assistant message in the same
    commit, unless the run already has one (finalize stored the answer before the failure)."""
    async with deps.sessionmaker() as db:
        rows = await db.execute(
            update(AgentRun)
            .where(AgentRun.id == deps.run_id)
            .values(status="FAILED", error_code=code, completed_at=datetime.now(UTC))
            .returning(AgentRun.thread_id, AgentRun.conversation_id)
        )
        ended = list(rows.all())
        thread_ids = [row.thread_id for row in ended]
        if reply is not None and ended:
            answered = await db.scalar(
                select(Message.id)
                .where(Message.agent_run_id == deps.run_id, Message.role == "assistant")
                .limit(1)
            )
            if answered is None:
                conversation_id = ended[0].conversation_id
                db.add(
                    Message(
                        conversation_id=conversation_id,
                        organization_id=deps.auth.org_id,
                        role="assistant",
                        content=reply,
                        citations=[],
                        agent_run_id=deps.run_id,
                    )
                )
                await db.execute(
                    update(Conversation)
                    .where(Conversation.id == conversation_id)
                    .values(updated_at=datetime.now(UTC))
                )
        await db.commit()
    await forget_checkpoints(deps.settings, thread_ids)


async def _pause(deps: AgentDeps, state: AgentState) -> list[Event]:
    """The graph stopped at the approval interrupt: store the run so far as AWAITING_APPROVAL."""
    provider, _, model = state["model"].partition("/")
    async with deps.sessionmaker() as db:
        run = await db.get(AgentRun, deps.run_id)
        assert run is not None
        run.status = "AWAITING_APPROVAL"
        run.iterations = state["iterations"]
        run.input_tokens, run.output_tokens = state["input_tokens"], state["output_tokens"]
        run.provider, run.model = provider or None, model or None
        run.reasoning_summary = summarise(state["steps"], "awaiting_approval")
        run.latency_ms = (run.latency_ms or 0) + round((time.perf_counter() - deps.started) * 1000)
        await db.commit()
    pending = state["pending"]
    assert pending is not None
    return [
        Event(
            "approval_required",
            {k: pending[k] for k in ("tool_call_id", "step", "arguments", "summary")}
            | {"tool": pending["name"]},
        ),
        Event("usage", usage(state, deps.settings)),
        Event(
            "done",
            {"run_id": str(deps.run_id), "status": "AWAITING_APPROVAL", "message_id": None},
        ),
    ]


async def _segment(deps: AgentDeps, thread_id: str, graph_input: Any) -> AsyncIterator[Event]:
    """Stream the graph until it ends or pauses; the checkpoint lives in Postgres meanwhile."""
    from app.modules.agent.graph import build_graph

    config: Any = {"configurable": {"thread_id": thread_id}}
    async with checkpointer(deps.settings) as saver:
        graph = build_graph(saver)
        async with asyncio.timeout(deps.settings.run_timeout_s):
            async for chunk in graph.astream(
                graph_input, config, context=deps, stream_mode="custom"
            ):
                yield Event(chunk["event"], chunk["data"])
        snapshot = await graph.aget_state(config)
        if snapshot.next:
            values: AgentState = snapshot.values  # type: ignore[assignment]
            for event in await _pause(deps, values):
                yield event
        else:
            await saver.adelete_thread(thread_id)  # finished: the checkpoint is no longer needed


async def _guarded(deps: AgentDeps, events: AsyncIterator[Event]) -> AsyncIterator[Event]:
    """Every exit marks the run: a timeout, an error or a cancellation (shutdown) ends it FAILED,
    so no run is left RUNNING."""
    try:
        async for event in events:
            yield event
    except TimeoutError:
        await _fail(deps, "run_timeout", TIMEOUT_REPLY)
        yield Event("error", _problem("run_timeout", TIMEOUT_REPLY))
    except asyncio.CancelledError:
        await asyncio.shield(_fail(deps, "interrupted"))
        raise
    except Exception as exc:
        log.exception("agent run failed run=%s error=%s", deps.run_id, type(exc).__name__)
        await _fail(deps, "internal_error", FAILED_REPLY)
        yield Event("error", _problem("internal_error", FAILED_REPLY))


async def _run_event(deps: AgentDeps) -> tuple[AgentRun, Event]:
    async with deps.sessionmaker() as db:
        run = await db.get(AgentRun, deps.run_id)
        assert run is not None
    code = run_code(run.run_number)
    return run, Event("run", {"run_id": str(run.id), "code": code, "status": "RUNNING"})


async def _start(deps: AgentDeps, history: list[BaseMessage], text: str) -> AsyncIterator[Event]:
    run, first = await _run_event(deps)
    yield first
    async with deps.sessionmaker() as db:
        org = await db.get(Organization, deps.auth.org_id)
        assert org is not None
    state: AgentState = {
        "messages": [SystemMessage(SYSTEM.format(org=org.name)), *history, HumanMessage(text)],
        "iterations": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "retrieved": [],
        "steps": [],
        "model": "",
        "stop": None,
        "pending": None,
    }
    async for event in _segment(deps, run.thread_id, state):
        yield event


async def _resume(deps: AgentDeps, decision: str) -> AsyncIterator[Event]:
    run, first = await _run_event(deps)
    yield first
    async for event in _segment(deps, run.thread_id, Command(resume=decision)):
        yield event


def run_agent(
    deps: AgentDeps, conversation_id: uuid.UUID, history: list[BaseMessage], text: str
) -> AsyncIterator[Event]:
    """Run the graph for one user message; yields the SSE events in order."""
    return _guarded(deps, _start(deps, history, text))


def resume_agent(deps: AgentDeps, decision: Literal["approve", "reject"]) -> AsyncIterator[Event]:
    """Continue a run paused for approval, after the decision was recorded on its tool call."""
    return _guarded(deps, _resume(deps, decision))


async def reap_stale_runs(db: AsyncSession, settings: Settings) -> int:
    """RUNNING past RUN_TIMEOUT_S (+60 s margin) since it started or resumed means its process
    died: FAILED. Approvals left waiting over 7 days: CANCELLED."""
    # The DB clock, like started_at's server default: host and DB clocks can drift apart.
    cutoff = func.now() - timedelta(seconds=settings.run_timeout_s + 60)
    dead = await db.scalars(
        update(AgentRun)
        .where(
            AgentRun.status == "RUNNING",
            func.coalesce(AgentRun.resumed_at, AgentRun.started_at) < cutoff,
        )
        .values(status="FAILED", error_code="interrupted", completed_at=datetime.now(UTC))
        .returning(AgentRun.thread_id)
    )
    dead_ids = list(dead)
    expired = await db.scalars(
        update(AgentRun)
        .where(
            AgentRun.status == "AWAITING_APPROVAL",
            AgentRun.started_at < func.now() - timedelta(days=7),
        )
        .values(status="CANCELLED", completed_at=datetime.now(UTC))
        .returning(AgentRun.thread_id)
    )
    ended = dead_ids + list(expired)
    await db.commit()
    await forget_checkpoints(settings, ended)
    return len(ended)
