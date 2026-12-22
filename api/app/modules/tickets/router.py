import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from sqlalchemy import tuple_

from app.core.deps import CurrentUser, Db
from app.core.errors import ApiError
from app.core.pagination import decode_cursor, encode_cursor
from app.modules.tickets.repo import ticket_out, visible_tickets
from app.modules.tickets.schemas import TicketOut, TicketPage
from app.modules.tools.models import SupportTicket

router = APIRouter(prefix="/tickets", tags=["tickets"])


@router.get("")
async def list_tickets(
    ctx: CurrentUser,
    db: Db,
    status: Literal["OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"] | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> TicketPage:
    stmt = visible_tickets(ctx)
    if status:
        stmt = stmt.where(SupportTicket.status == status)
    if cursor:
        stmt = stmt.where(
            tuple_(SupportTicket.created_at, SupportTicket.id) < decode_cursor(cursor)
        )
    order = (SupportTicket.created_at.desc(), SupportTicket.id.desc())
    rows = list((await db.execute(stmt.order_by(*order).limit(limit + 1))).all())
    more, rows = len(rows) > limit, rows[:limit]
    last = rows[-1][0] if more else None
    return TicketPage(
        items=[ticket_out(t, number, run) for t, number, run in rows],
        next_cursor=encode_cursor(last.created_at, last.id) if last else None,
    )


@router.get("/{ticket_id}")
async def get_ticket(ticket_id: uuid.UUID, ctx: CurrentUser, db: Db) -> TicketOut:
    row = (await db.execute(visible_tickets(ctx).where(SupportTicket.id == ticket_id))).first()
    if row is None:
        raise ApiError(404, "not_found", "Ticket not found.")
    return ticket_out(*row)
