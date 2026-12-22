"""Record the showcase: the three chat suggestions run for real on the demo org, the ticket write
approved, then marked is_showcase so /showcase replays them once the live quota is spent.

uv run python -m app.cli.record_showcase   (uses the configured free model, LLM_PROVIDER)
"""

import asyncio
import sys
import uuid
from datetime import date
from types import SimpleNamespace

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cli.business_data import seed_business_data
from app.cli.seed import seed_demo, seed_demo_documents
from app.core.config import Settings, get_settings
from app.core.deps import AuthContext
from app.infrastructure.db import make_engine, make_sessionmaker
from app.infrastructure.llm.factory import ModelSlot, build_slots
from app.modules.agent import approval
from app.modules.agent.models import AgentRun, ToolCall
from app.modules.conversations.models import Conversation
from app.modules.evaluations.suites import run_case

SHOWCASE_PROMPTS = [  # the chat suggestions (src/components/chat/ChatWorkspace.tsx)
    "Can a customer return opened boxes of floor tiles?",
    "Was ORD-1042 delivered in full?",
    "Raise a ticket: ORD-1042 arrived with damaged tiles",
]


async def record(
    maker: async_sessionmaker[AsyncSession],
    settings: Settings,
    slots: list[ModelSlot],
    org_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[AgentRun]:
    """Run each prompt, approve a paused write; only if all three completed do they replace the
    showcase (a failed recording keeps the previous one)."""
    auth = AuthContext(user_id, org_id, "ADMIN", False, uuid.uuid4())
    state = SimpleNamespace(settings=settings, sessionmaker=maker, llm_slots=slots)
    async with maker() as db:
        conv = Conversation(
            organization_id=org_id, user_id=user_id, title=f"Showcase {date.today():%d %b %Y}"
        )
        db.add(conv)
        await db.commit()
    ids: list[uuid.UUID] = []
    for prompt in SHOWCASE_PROMPTS:
        outcome = await run_case(maker, settings, slots, auth, conv.id, prompt, False)
        if outcome.status == "AWAITING_APPROVAL":
            async with maker() as db:
                call = await db.scalar(
                    select(ToolCall).where(
                        ToolCall.agent_run_id == outcome.run_id,
                        ToolCall.status == "AWAITING_APPROVAL",
                    )
                )
                assert call is not None
                task, _ = await approval.decide(
                    db,
                    state,
                    auth,
                    outcome.run_id,
                    call.id,
                    "approve",
                    "Approved for the recording",
                    "showcase",
                )
            await task
        ids.append(outcome.run_id)
    async with maker() as db:
        runs = list(await db.scalars(select(AgentRun).where(AgentRun.id.in_(ids))))
        if any(r.status != "COMPLETED" for r in runs):
            return runs
        await db.execute(
            update(AgentRun).where(AgentRun.is_showcase.is_(True)).values(is_showcase=False)
        )
        await db.execute(update(AgentRun).where(AgentRun.id.in_(ids)).values(is_showcase=True))
        await db.commit()
        return list(await db.scalars(select(AgentRun).where(AgentRun.id.in_(ids))))


async def main() -> int:
    s = get_settings()
    engine = make_engine(s)
    maker = make_sessionmaker(engine)
    async with maker() as db:
        demo = await seed_demo(db)
        await seed_business_data(db, demo.org.id)
        await seed_demo_documents(db, demo)
    runs = await record(maker, s, build_slots(s), demo.org.id, demo.admin.id)
    await engine.dispose()
    for r in runs:
        print(f"{r.status:<10} {r.input}")
    return 0 if all(r.status == "COMPLETED" for r in runs) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
