"""Deciding a paused run: the row locks make a decision happen exactly once."""

import asyncio
import time
import uuid
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.deps import AuthContext
from app.core.errors import ApiError
from app.infrastructure.llm.guarded import GuardedModel
from app.modules.agent.events import Event
from app.modules.agent.models import AgentRun, ToolCall
from app.modules.agent.service import AgentDeps, checkpointer, resume_agent, visible_runs
from app.modules.conversations.service import llm_slots, spawn
from app.modules.tickets.repo import ticket_out, visible_tickets
from app.modules.tools.models import SupportTicket


async def _locked_run(db: AsyncSession, ctx: AuthContext, run_id: uuid.UUID) -> AgentRun:
    run = await db.scalar(
        select(AgentRun).where(AgentRun.id == run_id, *visible_runs(ctx)).with_for_update()
    )
    if run is None:  # foreign org, someone else's run, or another demo session
        raise ApiError(404, "not_found", "Run not found.")
    return run


async def _decided(db: AsyncSession, ctx: AuthContext, call: ToolCall) -> ApiError:
    row = (
        await db.execute(
            visible_tickets(ctx).where(SupportTicket.idempotency_key == call.idempotency_key)
        )
    ).first()
    ticket = ticket_out(*row).model_dump(mode="json") if row else None
    return ApiError(
        409,
        "already_decided",
        "This approval was already decided.",
        extra={"decision": call.status, "ticket": ticket},
    )


async def decide(
    db: AsyncSession,
    app_state: Any,
    ctx: AuthContext,
    run_id: uuid.UUID,
    tool_call_id: uuid.UUID,
    decision: Literal["approve", "reject"] | str,
    note: str | None,
    request_id: str,
) -> tuple["asyncio.Task[None]", "asyncio.Queue[Event | None]"]:
    """Record the decision under row locks, then resume the run in its own task."""
    run = await _locked_run(db, ctx, run_id)
    call = await db.scalar(
        select(ToolCall)
        .where(
            ToolCall.id == tool_call_id,
            ToolCall.agent_run_id == run.id,
            ToolCall.requires_approval.is_(True),
        )
        .with_for_update()
    )
    if call is None:
        raise ApiError(404, "not_found", "Approval not found.")
    if run.status != "AWAITING_APPROVAL" or call.status != "AWAITING_APPROVAL":
        raise await _decided(db, ctx, call)
    call.status = "APPROVED" if decision == "approve" else "REJECTED"
    call.decided_by, call.decided_at, call.decision_note = ctx.user_id, func.now(), note
    run.status, run.resumed_at = "RUNNING", func.now()
    await db.commit()
    settings, maker = app_state.settings, app_state.sessionmaker
    guarded = GuardedModel(llm_slots(app_state), maker, ctx.org_id, run_id, settings, request_id)
    deps = AgentDeps(ctx, maker, settings, run_id, guarded, time.perf_counter())
    return spawn(resume_agent(deps, "approve" if decision == "approve" else "reject"))


async def cancel(
    db: AsyncSession, ctx: AuthContext, settings: Settings, run_id: uuid.UUID
) -> AgentRun:
    run = await _locked_run(db, ctx, run_id)
    if run.status != "AWAITING_APPROVAL":
        raise ApiError(
            409, "not_awaiting_approval", "Only a run awaiting approval can be cancelled."
        )
    run.status, run.completed_at = "CANCELLED", func.now()
    await db.execute(
        update(ToolCall)
        .where(ToolCall.agent_run_id == run.id, ToolCall.status == "AWAITING_APPROVAL")
        .values(
            status="REJECTED",
            decided_by=ctx.user_id,
            decided_at=func.now(),
            decision_note="cancelled",
        )
    )
    await db.commit()
    await db.refresh(run)
    async with checkpointer(settings) as saver:
        await saver.adelete_thread(run.thread_id)
    return run
