import uuid
from datetime import datetime

from pydantic import BaseModel


class TicketOut(BaseModel):
    id: uuid.UUID
    code: str
    title: str
    description: str
    category: str
    priority: str
    status: str
    order_number: str | None
    agent_run_id: uuid.UUID | None
    created_at: datetime


class TicketPage(BaseModel):
    items: list[TicketOut]
    next_cursor: str | None
