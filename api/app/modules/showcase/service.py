"""Showcase replay (ADR-0009): a recorded real run re-emitted as the same SSE events, from its
stored rows, with no model call. A replay never asks for approval: the recorded decision shows
as the step's final status."""

import asyncio
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ApiError
from app.modules.agent.events import Event
from app.modules.agent.models import AgentRun, ToolCall
from app.modules.agent.nodes import _preview
from app.modules.agent.service import run_code
from app.modules.auth.models import Organization
from app.modules.conversations.models import Message

STEP_CAP_S = 1.5
TOKEN_S = 0.02
WORD = re.compile(r"\S+\s*")
Paced = list[tuple[float, Event]]  # (seconds to wait before the event, event)


def _showcase() -> Any:
    return (
        select(AgentRun)
        .join(Organization, Organization.id == AgentRun.organization_id)
        .where(
            AgentRun.is_showcase.is_(True),
            AgentRun.status == "COMPLETED",
            Organization.is_demo.is_(True),
        )
    )


async def list_showcase(db: AsyncSession) -> list[dict[str, Any]]:
    runs = list(await db.scalars(_showcase().order_by(AgentRun.started_at.desc()).limit(10)))
    tools: dict[uuid.UUID, list[str]] = {r.id: [] for r in runs}
    calls = await db.execute(
        select(ToolCall.agent_run_id, ToolCall.tool_name)
        .where(ToolCall.agent_run_id.in_(tools))
        .order_by(ToolCall.step)
    )
    for run_id, name in calls:
        tools[run_id].append(name)
    return [
        {
            "id": str(r.id),
            "code": run_code(r.run_number),
            "input": r.input,
            "recorded_at": (r.completed_at or r.started_at).isoformat(),
            "tools": tools[r.id],
        }
        for r in runs
    ]


async def recorded_events(db: AsyncSession, run_id: uuid.UUID, settings: Settings) -> Paced:
    """Everything the replay will send, read up front so streaming needs no database."""
    run = await db.scalar(_showcase().where(AgentRun.id == run_id))
    if run is None:
        raise ApiError(404, "not_found", "Recorded run not found.")
    calls = list(
        await db.scalars(
            select(ToolCall).where(ToolCall.agent_run_id == run.id).order_by(ToolCall.step)
        )
    )
    message = await db.scalar(
        select(Message)
        .where(Message.agent_run_id == run.id, Message.role == "assistant")
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    code = run_code(run.run_number)
    recorded_at = (run.completed_at or run.started_at).isoformat()
    out: Paced = [
        (0, Event("replay", {"recorded_at": recorded_at})),
        (0, Event("run", {"run_id": str(run.id), "code": code, "status": "RUNNING"})),
        (0, Event("status", {"phase": "thinking"})),
    ]
    for c in calls:
        phase = "retrieving" if c.tool_name == "search_knowledge" else "calling_tool"
        out.append((0.3, Event("status", {"phase": phase})))
        step = {"tool_call_id": str(c.id), "step": c.step, "tool": c.tool_name}
        out.append((0, Event("step", step | {"arguments": c.arguments, "status": "PENDING"})))
        latency = c.latency_ms or 0
        preview = _preview(c.tool_name, c.status, c.result or {}, c.error_message)
        result = {"status": c.status, "result_preview": preview, "latency_ms": latency}
        out.append((min(latency / 1000, STEP_CAP_S), Event("step_result", step | result)))
    out.append((0.3, Event("status", {"phase": "generating"})))
    answer = message.content if message else ""
    out.extend((TOKEN_S, Event("token", {"content": w})) for w in WORD.findall(answer))
    out.extend((0, Event("citation", c)) for c in (message.citations if message else []))
    usage = {
        "input_tokens": run.input_tokens,
        "output_tokens": run.output_tokens,
        "iterations": run.iterations,
        "budget": {
            "max_tokens": settings.agent_max_tokens_per_run,
            "max_iterations": settings.agent_max_iterations,
        },
    }
    out.append((0, Event("usage", usage)))
    done = {
        "run_id": str(run.id),
        "status": run.status,
        "message_id": str(message.id) if message else None,
    }
    out.append((0, Event("done", done)))
    return out


async def paced(items: Paced, pace: float) -> AsyncIterator[Event]:
    for wait, event in items:
        if wait and pace:
            await asyncio.sleep(wait * pace)
        yield event
