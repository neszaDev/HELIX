"""The one write tool. It runs only after a person approves the proposal (agent approval node)."""

import hashlib
import json
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.modules.agent.models import AgentRun, ToolCall
from app.modules.auth.models import Organization
from app.modules.tools.base import Tool, ToolContext, ToolOutcome
from app.modules.tools.models import Order, SupportTicket


class CreateSupportTicketArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=5, max_length=200)
    description: str = Field(min_length=10, max_length=2000)
    category: Literal["DAMAGED", "DELAYED", "WRONG_ITEM", "RETURN", "BILLING", "OTHER"]
    priority: Literal["LOW", "MEDIUM", "HIGH", "URGENT"]
    order_number: str | None = Field(
        default=None, pattern=r"^ORD-\d{4}$", description="Order number like ORD-1042, if any"
    )


def idempotency_key(run_id: uuid.UUID, args: dict[str, Any]) -> str:
    return hashlib.sha256(f"{run_id}:{json.dumps(args, sort_keys=True)}".encode()).hexdigest()


def ticket_code(number: int) -> str:
    return f"TCK-{number:04d}"


async def _order_id(ctx: ToolContext, order_number: str | None) -> uuid.UUID | None:
    if order_number is None:
        return None
    return await ctx.db.scalar(
        select(Order.id).where(
            Order.organization_id == ctx.auth.org_id, Order.order_number == order_number
        )
    )


async def _preflight(ctx: ToolContext, args: CreateSupportTicketArgs) -> str | None:
    """Checked before asking for approval, so nobody approves a ticket that cannot be created."""
    if args.order_number and await _order_id(ctx, args.order_number) is None:
        return f"unknown order {args.order_number}"
    return None


def _out(ticket: SupportTicket, order_number: str | None) -> dict[str, Any]:
    return {
        "id": str(ticket.id),
        "code": ticket_code(ticket.ticket_number),
        "title": ticket.title,
        "category": ticket.category,
        "priority": ticket.priority,
        "status": ticket.status,
        "order_number": order_number,
    }


async def _existing(ctx: ToolContext, key: str) -> SupportTicket | None:
    return await ctx.db.scalar(
        select(SupportTicket).where(
            SupportTicket.organization_id == ctx.auth.org_id, SupportTicket.idempotency_key == key
        )
    )


async def _run(ctx: ToolContext, args: CreateSupportTicketArgs) -> ToolOutcome:
    """ctx.auth is the approver; the ticket is created on behalf of the run's requester."""
    key = idempotency_key(ctx.run_id, args.model_dump())
    found = await _existing(ctx, key)
    if found is None:
        requester = await ctx.db.scalar(select(AgentRun.user_id).where(AgentRun.id == ctx.run_id))
        number = await ctx.db.scalar(
            update(Organization)
            .where(Organization.id == ctx.auth.org_id)
            .values(last_ticket_number=Organization.last_ticket_number + 1)
            .returning(Organization.last_ticket_number)
        )
        await ctx.db.execute(
            insert(SupportTicket)
            .values(
                organization_id=ctx.auth.org_id,
                ticket_number=number,
                created_by=requester,
                approved_by=ctx.auth.user_id,
                tool_call_id=await ctx.db.scalar(
                    select(ToolCall.id).where(
                        ToolCall.agent_run_id == ctx.run_id, ToolCall.step == ctx.step
                    )
                ),
                order_id=await _order_id(ctx, args.order_number),
                title=args.title,
                description=args.description,
                category=args.category,
                priority=args.priority,
                idempotency_key=key,
            )
            .on_conflict_do_nothing(
                index_elements=["organization_id", "idempotency_key"],
                index_where=SupportTicket.idempotency_key.is_not(None),
            )
        )
        await ctx.db.commit()
        ticket = await _existing(ctx, key)
        assert ticket is not None
        return ToolOutcome({"ticket": _out(ticket, args.order_number), "duplicate": False})
    return ToolOutcome({"ticket": _out(found, args.order_number), "duplicate": True})


TOOL = Tool(
    name="create_support_ticket",
    description=(
        "Propose a support ticket. It is created only after a person approves it. "
        "Use only when the user asks to raise or log a ticket."
    ),
    args_model=CreateSupportTicketArgs,
    cls="write",
    run=_run,
    preflight=_preflight,
)
