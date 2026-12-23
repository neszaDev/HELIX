"""Nightly upkeep: `python -m app.cli.maintenance`. Prints counts only. Safe to run repeatedly."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli import seed
from app.core.config import Settings, get_settings
from app.core.deps import IDLE_TIMEOUT
from app.core.ratelimit import UsageCounter
from app.infrastructure.db import make_engine, make_sessionmaker
from app.modules.agent.models import AgentRun, ToolCall
from app.modules.agent.service import forget_checkpoints
from app.modules.auth.models import AuthSession, Organization
from app.modules.conversations.models import Conversation
from app.modules.evaluations.models import EvaluationRun
from app.modules.tools.models import SupportTicket

COUNTER_RETENTION = timedelta(days=2)  # the longest window is a day; keep one spare
DEMO_RETENTION = timedelta(hours=24)


async def purge(db: AsyncSession, now: datetime) -> dict[str, int]:
    """Delete expired or idle sessions and rate-limit counters past retention; commits."""
    sessions = await db.execute(
        delete(AuthSession).where(
            or_(AuthSession.expires_at <= now, AuthSession.last_seen_at <= now - IDLE_TIMEOUT)
        )
    )
    counters = await db.execute(
        delete(UsageCounter).where(UsageCounter.window_start < now - COUNTER_RETENTION)
    )
    await db.commit()
    return {"sessions": sessions.rowcount, "counters": counters.rowcount}  # type: ignore[attr-defined]


async def reset_demo(db: AsyncSession, now: datetime, settings: Settings) -> dict[str, int]:
    """Delete demo visitors' conversations idle past retention, the tickets and checkpoints their
    runs left, and non-baseline evaluation runs past retention.

    Only demo orgs; conversations holding a showcase run are kept, as is seeded data (no runs).
    Commits.
    """
    doomed = (
        select(Conversation.id)
        .join(Organization, Organization.id == Conversation.organization_id)
        .where(
            Organization.is_demo.is_(True),
            Conversation.updated_at < now - DEMO_RETENTION,
            ~exists().where(
                AgentRun.conversation_id == Conversation.id, AgentRun.is_showcase.is_(True)
            ),
        )
    )
    # Tickets outlive their tool call (SET NULL), so they go first, while the link still exists.
    tickets = await db.execute(
        delete(SupportTicket).where(
            SupportTicket.tool_call_id.in_(
                select(ToolCall.id)
                .join(AgentRun, AgentRun.id == ToolCall.agent_run_id)
                .where(AgentRun.conversation_id.in_(doomed))
            )
        )
    )
    # Ended runs dropped theirs already; a run left waiting at the gate still holds one.
    threads = list(
        await db.scalars(select(AgentRun.thread_id).where(AgentRun.conversation_id.in_(doomed)))
    )
    conversations = await db.execute(delete(Conversation).where(Conversation.id.in_(doomed)))
    evaluations = await db.execute(
        delete(EvaluationRun).where(
            EvaluationRun.organization_id.in_(
                select(Organization.id).where(Organization.is_demo.is_(True))
            ),
            EvaluationRun.is_baseline.is_(False),
            EvaluationRun.started_at < now - DEMO_RETENTION,
        )
    )
    await db.commit()
    await forget_checkpoints(settings, threads)
    return {
        "tickets": tickets.rowcount,  # type: ignore[attr-defined]
        "conversations": conversations.rowcount,  # type: ignore[attr-defined]
        "evaluations": evaluations.rowcount,  # type: ignore[attr-defined]
    }


async def main() -> None:
    settings = get_settings()
    engine = make_engine(settings)
    now = datetime.now(UTC)
    async with make_sessionmaker(engine)() as db:
        print(f"purged {await purge(db, now)}")
        if settings.demo_mode:
            print(f"demo reset {await reset_demo(db, now, settings)}")
    await engine.dispose()
    await seed.main()


if __name__ == "__main__":
    asyncio.run(main())
