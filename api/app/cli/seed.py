"""Seed the fictional demo organisation: `python -m app.cli.seed`. Safe to run repeatedly."""

import asyncio
import secrets
import time
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.business_data import seed_business_data
from app.cli.pdf import text_pdf
from app.core.config import get_settings
from app.core.security import hash_password_async
from app.infrastructure.db import make_engine, make_sessionmaker
from app.modules.auth.models import Organization, User
from app.modules.documents import service as documents
from app.modules.documents.models import Document

DEMO_ORG_NAME = "Bricklore Supply Co. (demo)"
DEMO_DOMAIN = "bricklore.example"  # reserved: registration refuses it
DEMO_DOCS_DIR = Path(__file__).parent / "demo_docs"
PAGE_BREAK = "\n---page---\n"
DEMO_AGENT_EMAIL = "demo-agent@bricklore.example"
DEMO_ADMIN_EMAIL = "demo-admin@bricklore.example"


class DemoOrg(NamedTuple):
    org: Organization
    agent: User
    admin: User


async def seed_demo(db: AsyncSession) -> DemoOrg:
    """Create whatever part of the demo org is missing; commits. Serialised by an advisory lock."""
    await db.execute(text("select pg_advisory_xact_lock(hashtext('helix_seed_demo'))"))
    users = {
        u.email: u
        for u in await db.scalars(
            select(User).where(
                User.is_demo.is_(True), User.email.in_([DEMO_AGENT_EMAIL, DEMO_ADMIN_EMAIL])
            )
        )
    }
    org = await db.get(Organization, next(iter(users.values())).organization_id) if users else None
    if org is None:
        org = Organization(name=DEMO_ORG_NAME, is_demo=True)
        db.add(org)
        await db.flush()
    for email, name, role in (
        (DEMO_AGENT_EMAIL, "Demo Support Agent", "EMPLOYEE"),
        (DEMO_ADMIN_EMAIL, "Demo Admin", "ADMIN"),
    ):
        if email in users:
            continue
        # Unusable: nobody ever learns this password; demo access is POST /auth/demo only.
        users[email] = User(
            organization_id=org.id,
            email=email,
            full_name=name,
            password_hash=await hash_password_async(secrets.token_urlsafe(32)),
            role=role,
            is_demo=True,
        )
        db.add(users[email])
    await db.commit()
    return DemoOrg(org, users[DEMO_AGENT_EMAIL], users[DEMO_ADMIN_EMAIL])


def demo_document_files() -> Iterator[tuple[str, bytes]]:
    """(filename, bytes) per authored document; `*.pdf.txt` sources are rendered to PDF."""
    for path in sorted(DEMO_DOCS_DIR.glob("*.txt")):
        source = path.read_text()
        if path.name.endswith(".pdf.txt"):
            yield path.name.removesuffix(".txt"), text_pdf(source.split(PAGE_BREAK))
        else:
            yield path.name, source.encode()


async def seed_demo_documents(db: AsyncSession, demo: DemoOrg) -> int:
    """Upload and ingest each authored document the demo org lacks; returns how many were added."""
    existing = set(
        await db.scalars(
            select(Document.filename).where(
                Document.organization_id == demo.org.id, Document.is_seeded.is_(True)
            )
        )
    )
    added = 0
    for filename, data in demo_document_files():
        if filename in existing:
            continue
        await documents.upload(
            db, demo.org.id, demo.admin.id, filename, data, get_settings(), seeded=True
        )
        added += 1
    return added


async def seed_demo_baseline(db: AsyncSession, demo: DemoOrg) -> bool:
    """Run the retrieval eval at the configured defaults and mark it the demo baseline, once."""
    # Local import: the eval corpus imports this module for the demo documents.
    from app.modules.evaluations import service as evaluations
    from app.modules.evaluations.models import EvaluationRun
    from app.modules.evaluations.schemas import EvalConfig

    existing = select(EvaluationRun.id).where(
        EvaluationRun.organization_id == demo.org.id, EvaluationRun.is_baseline.is_(True)
    )
    if await db.scalar(existing) is not None:
        return False
    s = get_settings()
    config = EvalConfig(
        chunk_size=s.chunk_tokens,
        overlap=s.chunk_overlap,
        top_k=s.top_k,
        threshold=s.similarity_threshold,
        embedding_model=s.embedding_model,
    )
    run = await evaluations.run_retrieval_eval(db, demo.org.id, None, "helix-core", config)
    if run.status != "COMPLETED":
        return False
    await evaluations.set_baseline(db, run)
    return True


async def main() -> None:
    settings = get_settings()
    if not settings.demo_mode:
        print("DEMO_MODE is off; skipping demo seed")
        return
    engine = make_engine(settings)
    async with make_sessionmaker(engine)() as db:
        demo = await seed_demo(db)
        started = time.perf_counter()
        added = await seed_demo_documents(db, demo)
        baseline = await seed_demo_baseline(db, demo)
        business = await seed_business_data(db, demo.org.id)
    await engine.dispose()
    elapsed = time.perf_counter() - started
    print(
        f"demo org ready: {demo.org.id}; {added} documents ingested and"
        f" {'an' if baseline else 'no new'} eval baseline, {business} business rows"
        f" in {elapsed:.1f}s"
    )


if __name__ == "__main__":
    asyncio.run(main())
