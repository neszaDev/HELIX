import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import exists, func, select, tuple_

from app.core.deps import CurrentUser, Db
from app.core.errors import ApiError
from app.core.pagination import decode_cursor, encode_cursor
from app.core.sse import sse
from app.modules.agent import approval
from app.modules.agent.models import AgentRun, LlmCall, ToolCall
from app.modules.agent.schemas import (
    ApprovalItem,
    ApprovalPage,
    CancelOut,
    DecisionIn,
    LlmCallOut,
    RunDetail,
    RunItem,
    RunMessage,
    RunPage,
    ToolCallOut,
)
from app.modules.agent.service import reap_stale_runs, run_code, visible_runs
from app.modules.conversations.models import Message

router = APIRouter(prefix="/agent", tags=["agent"])
approvals_router = APIRouter(tags=["agent"])
Status = Literal["RUNNING", "AWAITING_APPROVAL", "COMPLETED", "FAILED", "REJECTED", "CANCELLED"]


@router.get("/runs")
async def list_runs(
    ctx: CurrentUser,
    db: Db,
    request: Request,
    status: Status | None = None,
    mine: bool = False,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> RunPage:
    await reap_stale_runs(db, request.app.state.settings)
    tool_count = (
        select(func.count(ToolCall.id)).where(ToolCall.agent_run_id == AgentRun.id)
    ).scalar_subquery()
    approval = exists().where(ToolCall.agent_run_id == AgentRun.id, ToolCall.requires_approval)
    stmt = select(AgentRun, tool_count, approval).where(*visible_runs(ctx))
    if status:
        stmt = stmt.where(AgentRun.status == status)
    if mine:
        stmt = stmt.where(AgentRun.user_id == ctx.user_id)
    if cursor:
        stmt = stmt.where(tuple_(AgentRun.started_at, AgentRun.id) < decode_cursor(cursor))
    stmt = stmt.order_by(AgentRun.started_at.desc(), AgentRun.id.desc()).limit(limit + 1)
    rows = list((await db.execute(stmt)).all())
    more, rows = len(rows) > limit, rows[:limit]
    items = [
        RunItem(
            id=r.id,
            code=run_code(r.run_number),
            status=r.status,
            input=r.input,
            tool_count=count,
            input_tokens=r.input_tokens,
            output_tokens=r.output_tokens,
            latency_ms=r.latency_ms,
            started_at=r.started_at,
            requires_approval=needs,
        )
        for r, count, needs in rows
    ]
    last = rows[-1][0] if more else None
    return RunPage(
        items=items, next_cursor=encode_cursor(last.started_at, last.id) if last else None
    )


@router.get("/runs/{run_id}")
async def run_detail(run_id: uuid.UUID, ctx: CurrentUser, db: Db, request: Request) -> RunDetail:
    await reap_stale_runs(db, request.app.state.settings)
    run = await db.scalar(select(AgentRun).where(AgentRun.id == run_id, *visible_runs(ctx)))
    if run is None:
        raise ApiError(404, "not_found", "Run not found.")
    calls = await db.scalars(
        select(ToolCall).where(ToolCall.agent_run_id == run.id).order_by(ToolCall.step)
    )
    llm = await db.scalars(
        select(LlmCall).where(LlmCall.agent_run_id == run.id).order_by(LlmCall.created_at)
    )
    msgs = await db.scalars(
        select(Message)
        .where(Message.agent_run_id == run.id)
        .order_by(Message.created_at, Message.role.desc())
    )
    return RunDetail(
        **{k: getattr(run, k) for k in RunDetail.model_fields if hasattr(run, k) and k != "code"},
        code=run_code(run.run_number),
        tool_calls=[ToolCallOut.model_validate(c, from_attributes=True) for c in calls],
        llm_calls=[LlmCallOut.model_validate(c, from_attributes=True) for c in llm],
        messages=[RunMessage.model_validate(m, from_attributes=True) for m in msgs],
    )


async def _decide(
    run_id: uuid.UUID, body: DecisionIn, ctx: CurrentUser, db: Db, request: Request, decision: str
) -> StreamingResponse:
    request_id = str(getattr(request.state, "request_id", ""))
    _, queue = await approval.decide(
        db, request.app.state, ctx, run_id, body.tool_call_id, decision, body.note, request_id
    )
    return sse(queue)


@router.post("/runs/{run_id}/approve", response_class=StreamingResponse)
async def approve(
    run_id: uuid.UUID, body: DecisionIn, ctx: CurrentUser, db: Db, request: Request
) -> StreamingResponse:
    """Records the approval, then resumes the run; streams its events as SSE (docs/API.md)."""
    return await _decide(run_id, body, ctx, db, request, "approve")


@router.post("/runs/{run_id}/reject", response_class=StreamingResponse)
async def reject(
    run_id: uuid.UUID, body: DecisionIn, ctx: CurrentUser, db: Db, request: Request
) -> StreamingResponse:
    return await _decide(run_id, body, ctx, db, request, "reject")


@router.post("/runs/{run_id}/cancel")
async def cancel(run_id: uuid.UUID, ctx: CurrentUser, db: Db, request: Request) -> CancelOut:
    run = await approval.cancel(db, ctx, request.app.state.settings, run_id)
    return CancelOut(id=run.id, status=run.status)


@approvals_router.get("/approvals")
async def pending_approvals(
    ctx: CurrentUser, db: Db, status: Literal["pending"] = "pending"
) -> ApprovalPage:
    rows = await db.execute(
        select(ToolCall, AgentRun.run_number)
        .join(AgentRun, AgentRun.id == ToolCall.agent_run_id)
        .where(
            *visible_runs(ctx),
            ToolCall.status == "AWAITING_APPROVAL",
            AgentRun.status == "AWAITING_APPROVAL",
        )
        .order_by(ToolCall.created_at.desc())
        .limit(100)
    )
    return ApprovalPage(
        items=[
            ApprovalItem(
                tool_call_id=c.id,
                run_id=c.agent_run_id,
                run_code=run_code(n),
                tool=c.tool_name,
                arguments=c.arguments,
                created_at=c.created_at,
            )
            for c, n in rows
        ]
    )
