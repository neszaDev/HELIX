import itertools
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cli.business_data import seed_business_data
from app.cli.maintenance import purge, reset_demo
from app.cli.seed import seed_demo
from app.core.config import Settings
from app.core.ratelimit import UsageCounter
from app.modules.agent.models import AgentRun, ToolCall
from app.modules.auth.models import AuthSession, User
from app.modules.conversations.models import Conversation
from app.modules.evaluations.models import EvaluationRun
from app.modules.tools.models import Order, Product, SupportTicket
from tests.conftest import make_member
from tests.test_approval import maker, propose

__all__ = ["maker"]  # fixture re-export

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
    db: AsyncSession, app_settings: Settings
) -> None:
    demo = await seed_demo(db)
    conv_id, ticket_id = await chat(db, demo.agent, age=timedelta(hours=25))

    assert await reset_demo(db, NOW, app_settings) == {
        "tickets": 1,
        "conversations": 1,
        "evaluations": 0,
    }
    assert await db.get(Conversation, conv_id) is None
    assert await db.get(SupportTicket, ticket_id) is None
    assert await db.scalar(select(func.count()).select_from(AgentRun)) == 0


async def test_demo_reset_keeps_seed_showcase_and_other_orgs(
    db: AsyncSession, app_settings: Settings
) -> None:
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

    assert await reset_demo(db, NOW, app_settings) == {
        "tickets": 0,
        "conversations": 0,
        "evaluations": 0,
    }
    for conv_id, ticket_id in kept:
        assert await db.get(Conversation, conv_id) is not None
        assert await db.get(SupportTicket, ticket_id) is not None
    for model, before in counts.items():
        assert await db.scalar(select(func.count()).select_from(model)) == before


async def _checkpoints(db: AsyncSession, thread_id: str) -> int:
    q = text("select count(*) from checkpoints where thread_id = :t")
    return int(await db.scalar(q, {"t": thread_id}) or 0)


async def test_demo_reset_drops_the_checkpoint_of_a_run_left_at_the_gate(
    db: AsyncSession, maker: async_sessionmaker[AsyncSession], app_settings: Settings
) -> None:
    demo = await seed_demo(db)
    _, waiting = await propose(db, maker, demo.agent, app_settings)
    assert await _checkpoints(db, waiting.thread_id) > 0
    await db.execute(
        update(Conversation)
        .where(Conversation.id == waiting.conversation_id)
        .values(updated_at=NOW - timedelta(hours=25))
    )
    await db.commit()

    await reset_demo(db, NOW, app_settings)
    assert await _checkpoints(db, waiting.thread_id) == 0


async def test_demo_reset_expires_old_demo_eval_runs_but_keeps_baselines_and_other_orgs(
    db: AsyncSession, app_settings: Settings
) -> None:
    demo = await seed_demo(db)
    other = await make_member(db, "Real Org", "admin@real.test")

    def evaluation(org_id: uuid.UUID, age: timedelta, baseline: bool = False) -> EvaluationRun:
        return EvaluationRun(
            organization_id=org_id,
            dataset_name="helix-core",
            dataset_version="1",
            config={},
            status="COMPLETED",
            is_baseline=baseline,
            started_at=NOW - age,
        )

    old = evaluation(demo.org.id, timedelta(hours=25))
    kept = [
        evaluation(demo.org.id, timedelta(days=3), baseline=True),
        evaluation(demo.org.id, timedelta(hours=1)),
        evaluation(other.organization_id, timedelta(hours=25)),
    ]
    db.add_all([old, *kept])
    await db.commit()

    assert (await reset_demo(db, NOW, app_settings))["evaluations"] == 1
    assert await db.get(EvaluationRun, old.id) is None
    for run in kept:
        assert await db.get(EvaluationRun, run.id) is not None
