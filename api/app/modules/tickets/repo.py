"""Reading tickets. They are written only by an approved create_support_ticket call."""

import uuid

from sqlalchemy import Select, select

from app.core.deps import AuthContext
from app.modules.agent.models import AgentRun, ToolCall
from app.modules.agent.service import visible_runs
from app.modules.tickets.schemas import TicketOut
from app.modules.tools.create_support_ticket import ticket_code
from app.modules.tools.models import Order, SupportTicket


def visible_tickets(ctx: AuthContext) -> Select[SupportTicket, str, uuid.UUID]:
    """The org's tickets; a demo visitor sees only tickets from runs in their own session."""
    stmt = (
        select(SupportTicket, Order.order_number, ToolCall.agent_run_id)
        .outerjoin(Order, Order.id == SupportTicket.order_id)
        .outerjoin(ToolCall, ToolCall.id == SupportTicket.tool_call_id)
        .where(SupportTicket.organization_id == ctx.org_id)
    )
    if ctx.is_demo:
        stmt = stmt.where(ToolCall.agent_run_id.in_(select(AgentRun.id).where(*visible_runs(ctx))))
    return stmt


def ticket_out(
    ticket: SupportTicket, order_number: str | None, run_id: uuid.UUID | None
) -> TicketOut:
    return TicketOut(
        id=ticket.id,
        code=ticket_code(ticket.ticket_number),
        title=ticket.title,
        description=ticket.description,
        category=ticket.category,
        priority=ticket.priority,
        status=ticket.status,
        order_number=order_number,
        agent_run_id=run_id,
        created_at=ticket.created_at,
    )
