import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.deps import AuthContext
from app.infrastructure.llm.guarded import GuardedModel
from app.modules.agent.events import Event
from app.modules.agent.models import AgentRun
from app.modules.agent.prompts import SYSTEM
from app.modules.agent.state import AgentState
from app.modules.auth.models import Organization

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


@cache
def _graph() -> Any:
    from app.modules.agent.graph import build_graph

    return build_graph()


def _problem(code: str, detail: str) -> dict[str, Any]:
    return {
        "type": "about:blank",
        "title": "Agent run failed",
        "status": 500,
        "code": code,
        "detail": detail,
    }


async def _fail(deps: AgentDeps, code: str) -> None:
    async with deps.sessionmaker() as db:
        await db.execute(
            update(AgentRun)
            .where(AgentRun.id == deps.run_id)
            .values(status="FAILED", error_code=code, completed_at=datetime.now(UTC))
        )
        await db.commit()


async def run_agent(
    deps: AgentDeps, conversation_id: uuid.UUID, history: list[BaseMessage], text: str
) -> AsyncIterator[Event]:
    """Run the graph for one user message; yields the SSE events in order.

    Every exit marks the run: a timeout, an error or a cancellation (shutdown) ends it FAILED,
    so no run is left RUNNING.
    """
    try:
        async with deps.sessionmaker() as db:
            run = await db.get(AgentRun, deps.run_id)
            org = await db.get(Organization, deps.auth.org_id)
            assert run is not None and org is not None
        yield Event(
            "run", {"run_id": str(run.id), "code": run_code(run.run_number), "status": "RUNNING"}
        )
        state: AgentState = {
            "messages": [SystemMessage(SYSTEM.format(org=org.name)), *history, HumanMessage(text)],
            "iterations": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "retrieved": [],
            "steps": [],
            "model": "",
            "stop": None,
        }
        async with asyncio.timeout(deps.settings.run_timeout_s):
            async for chunk in _graph().astream(state, context=deps, stream_mode="custom"):
                yield Event(chunk["event"], chunk["data"])
    except TimeoutError:
        await _fail(deps, "run_timeout")
        yield Event("error", _problem("run_timeout", "The run took too long and was stopped."))
    except asyncio.CancelledError:
        await asyncio.shield(_fail(deps, "interrupted"))
        raise
    except Exception as exc:
        log.exception("agent run failed run=%s error=%s", deps.run_id, type(exc).__name__)
        await _fail(deps, "internal_error")
        yield Event("error", _problem("internal_error", "The run failed. Try again."))


async def reap_stale_runs(db: AsyncSession, settings: Settings) -> int:
    """RUNNING past RUN_TIMEOUT_S (+60 s margin) means its process died: mark it FAILED."""
    # The DB clock, like started_at's server default: host and DB clocks can drift apart.
    cutoff = func.now() - timedelta(seconds=settings.run_timeout_s + 60)
    result = await db.execute(
        update(AgentRun)
        .where(AgentRun.status == "RUNNING", AgentRun.started_at < cutoff)
        .values(status="FAILED", error_code="interrupted", completed_at=datetime.now(UTC))
    )
    await db.commit()
    return int(result.rowcount)  # type: ignore[attr-defined]
