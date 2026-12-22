import itertools
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.business_data import seed_business_data
from app.cli.maintenance import purge, reset_demo
from app.cli.seed import seed_demo
from app.core.ratelimit import UsageCounter
from app.modules.agent.models import AgentRun, ToolCall
from app.modules.auth.models import AuthSession, User
from app.modules.conversations.models import Conversation
from app.modules.tools.models import Order, Product, SupportTicket
from tests.conftest import make_member

pytestmark = pytest.mark.anyio
NOW = datetime.now(UTC)
_numbers = itertools.count(1)


def _session(user: User, *, expires: timedelta, seen: timedelta) -> AuthSession:
    return AuthSession(
        user_id=user.id,
        token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        csrf_token="c" * 43,
        expires_at=NOW + expires,
        last_seen_at=NOW + seen,
    )


async def chat(
    db: AsyncSession, user: User, *, age: timedelta, showcase: bool = False
) -> tuple[uuid.UUID, uuid.UUID]:
    """A conversation `age` old whose one run made a ticket: (conversation id, ticket id)."""
    n = next(_numbers)
    conv = Conversation(organization_id=user.organization_id, user_id=user.id, title="t")
    db.add(conv)
    await db.flush()
    run = AgentRun(
        organization_id=user.organization_id,
        conversation_id=conv.id,
        user_id=user.id,
        run_number=n,
        status="COMPLETED",
        input="Raise a ticket",
        thread_id=str(uuid.uuid4()),
        is_showcase=showcase,
    )
    db.add(run)
    await db.flush()
    call = ToolCall(
        organization_id=user.organization_id,
        agent_run_id=run.id,
        step=1,
        tool_name="create_support_ticket",
        arguments={"title": "t"},
        status="SUCCEEDED",
        requires_approval=True,
    )
    db.add(call)
    await db.flush()
    ticket = SupportTicket(
        organization_id=user.organization_id,
        ticket_number=1000 + n,
        created_by=user.id,
        tool_call_id=call.id,
        title="Damaged tiles",
        description="Arrived broken",
        category="DAMAGED",
        priority="MEDIUM",
    )
    db.add(ticket)
    await db.flush()
    conv.updated_at = NOW - age
    await db.commit()
    return conv.id, ticket.id


async def test_purge_removes_expired_sessions_and_old_counters_only(
    db: AsyncSession, org_a: User
) -> None:
    db.add_all(
        [
            _session(org_a, expires=-timedelta(minutes=1), seen=-timedelta(hours=1)),
            _session(org_a, expires=timedelta(days=3), seen=-timedelta(hours=25)),
            _session(org_a, expires=timedelta(days=3), seen=-timedelta(minutes=5)),
            UsageCounter(scope="runs:x", window_start=NOW - timedelta(days=3), count=4),
            UsageCounter(scope="runs:x", window_start=NOW - timedelta(hours=1), count=2),
        ]
    )
    await db.commit()

    assert await purge(db, NOW) == {"sessions": 2, "counters": 1}
    assert await db.scalar(select(func.count()).select_from(AuthSession)) == 1
    assert await db.scalar(select(func.count()).select_from(UsageCounter)) == 1


async def test_demo_reset_removes_old_visitor_conversations_and_their_tickets(
    db: AsyncSession,
) -> None:
    demo = await seed_demo(db)
    conv_id, ticket_id = await chat(db, demo.agent, age=timedelta(hours=25))

    assert await reset_demo(db, NOW) == {"tickets": 1, "conversations": 1}
    assert await db.get(Conversation, conv_id) is None
    assert await db.get(SupportTicket, ticket_id) is None
    assert await db.scalar(select(func.count()).select_from(AgentRun)) == 0


async def test_demo_reset_keeps_seed_showcase_and_other_orgs(db: AsyncSession) -> None:
    demo = await seed_demo(db)
    await seed_business_data(db, demo.org.id)
    other = await make_member(db, "Real Org", "admin@real.test")
    kept = [
        await chat(db, demo.agent, age=timedelta(hours=25), showcase=True),
        await chat(db, demo.agent, age=timedelta(hours=1)),
        await chat(db, other, age=timedelta(hours=25)),
    ]
    counts = {
        model: await db.scalar(select(func.count()).select_from(model))
        for model in (Product, Order, SupportTicket)
    }

    assert await reset_demo(db, NOW) == {"tickets": 0, "conversations": 0}
    for conv_id, ticket_id in kept:
        assert await db.get(Conversation, conv_id) is not None
        assert await db.get(SupportTicket, ticket_id) is not None
    for model, before in counts.items():
        assert await db.scalar(select(func.count()).select_from(model)) == before
