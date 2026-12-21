"""Seed the fictional demo organisation: `python -m app.cli.seed`. Safe to run repeatedly."""

import asyncio
import secrets
from typing import NamedTuple

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_password
from app.infrastructure.db import make_engine, make_sessionmaker
from app.modules.auth.models import Organization, User

DEMO_ORG_NAME = "Bricklore Supply Co. (demo)"
DEMO_AGENT_EMAIL = "demo-agent@bricklore.example"
DEMO_ADMIN_EMAIL = "demo-admin@bricklore.example"


class DemoOrg(NamedTuple):
    org: Organization
    agent: User
    admin: User


async def seed_demo(db: AsyncSession) -> DemoOrg:
    """Create the demo org and its two users once; commits. Serialised by an advisory lock."""
    await db.execute(text("select pg_advisory_xact_lock(hashtext('helix_seed_demo'))"))
    users = {
        u.email: u
        for u in await db.scalars(
            select(User).where(User.email.in_([DEMO_AGENT_EMAIL, DEMO_ADMIN_EMAIL]))
        )
    }
    if len(users) == 2:
        org = await db.get_one(Organization, users[DEMO_AGENT_EMAIL].organization_id)
        await db.commit()
        return DemoOrg(org, users[DEMO_AGENT_EMAIL], users[DEMO_ADMIN_EMAIL])
    org = Organization(name=DEMO_ORG_NAME, is_demo=True)
    db.add(org)
    await db.flush()
    made = {}
    for email, name, role in (
        (DEMO_AGENT_EMAIL, "Demo Support Agent", "EMPLOYEE"),
        (DEMO_ADMIN_EMAIL, "Demo Admin", "ADMIN"),
    ):
        # Unusable: nobody ever learns this password; demo access is POST /auth/demo only.
        made[email] = User(
            organization_id=org.id,
            email=email,
            full_name=name,
            password_hash=hash_password(secrets.token_urlsafe(32)),
            role=role,
            is_demo=True,
        )
        db.add(made[email])
    await db.commit()
    return DemoOrg(org, made[DEMO_AGENT_EMAIL], made[DEMO_ADMIN_EMAIL])


async def main() -> None:
    settings = get_settings()
    if not settings.demo_mode:
        print("DEMO_MODE is off; skipping demo seed")
        return
    engine = make_engine(settings)
    async with make_sessionmaker(engine)() as db:
        demo = await seed_demo(db)
    await engine.dispose()
    print(f"demo org ready: {demo.org.id}")


if __name__ == "__main__":
    asyncio.run(main())
