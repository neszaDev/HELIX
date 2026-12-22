import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.business_data import seed_business_data
from app.core.config import Settings
from app.core.deps import AuthContext
from app.modules.agent.service import create_run
from app.modules.auth.models import User
from app.modules.conversations.models import Conversation
from app.modules.tools.base import ToolContext
from app.modules.tools.create_support_ticket import (
    TOOL,
    CreateSupportTicketArgs,
    idempotency_key,
)
from app.modules.tools.models import SupportTicket

pytestmark = pytest.mark.anyio

VALID = {
    "title": "Damaged tiles on delivery",
    "description": "Two boxes arrived cracked.",
    "category": "DAMAGED",
    "priority": "HIGH",
    "order_number": "ORD-1042",
}


async def context(db: AsyncSession, user: User, settings: Settings) -> ToolContext:
    auth = AuthContext(user.id, user.organization_id, "EMPLOYEE", False, uuid.uuid4())
    conv = Conversation(organization_id=user.organization_id, user_id=user.id, title="t")
    db.add(conv)
    await db.commit()
    run = await create_run(db, auth, conv.id, "raise a ticket")
    return ToolContext(auth, db, settings, run.id, 1)


def test_ticket_args_validation() -> None:
    assert CreateSupportTicketArgs.model_validate(VALID).priority == "HIGH"
    for bad in (
        {**VALID, "category": "ANGRY"},
        {**VALID, "org_id": str(uuid.uuid4())},
        {**VALID, "order_number": "ord-1"},
        {**VALID, "title": "x"},
    ):
        with pytest.raises(ValidationError):
            CreateSupportTicketArgs.model_validate(bad)


def test_idempotency_key_stable_and_order_independent() -> None:
    run = uuid.uuid4()
    key = idempotency_key(run, VALID)
    assert key == idempotency_key(run, dict(reversed(list(VALID.items()))))
    assert key != idempotency_key(uuid.uuid4(), VALID)
    assert len(key) == 64


async def test_ticket_run_is_idempotent(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    await seed_business_data(db, org_a.organization_id)
    ctx = await context(db, org_a, app_settings)
    args = CreateSupportTicketArgs.model_validate(VALID)
    first = await TOOL.run(ctx, args)
    again = await TOOL.run(ctx, args)
    assert first.result["ticket"]["code"] == again.result["ticket"]["code"] == "TCK-0001"
    assert (first.result["duplicate"], again.result["duplicate"]) == (False, True)
    assert await db.scalar(select(func.count(SupportTicket.id))) == 1
    ticket = await db.scalar(select(SupportTicket))
    assert ticket is not None and ticket.created_by == org_a.id and ticket.order_id is not None


async def test_ticket_preflight_unknown_order(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    await seed_business_data(db, org_a.organization_id)
    ctx = await context(db, org_a, app_settings)
    assert TOOL.preflight is not None
    check = TOOL.preflight
    unknown = CreateSupportTicketArgs.model_validate({**VALID, "order_number": "ORD-9999"})
    assert await check(ctx, unknown) == "unknown order ORD-9999"
    assert await check(ctx, CreateSupportTicketArgs.model_validate(VALID)) is None
    no_order = CreateSupportTicketArgs.model_validate({**VALID, "order_number": None})
    assert await check(ctx, no_order) is None


async def test_ticket_numbers_per_org(
    db: AsyncSession, org_a: User, org_b: User, app_settings: Settings
) -> None:
    no_order = {**VALID, "order_number": None}
    codes = []
    for user, title in ((org_a, "First issue"), (org_a, "Second issue"), (org_b, "Other org")):
        ctx = await context(db, user, app_settings)
        args = CreateSupportTicketArgs.model_validate({**no_order, "title": title})
        codes.append((await TOOL.run(ctx, args)).result["ticket"]["code"])
    assert codes == ["TCK-0001", "TCK-0002", "TCK-0001"]
