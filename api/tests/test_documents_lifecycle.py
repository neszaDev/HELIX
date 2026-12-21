from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.seed import seed_demo
from app.core.config import get_settings
from app.modules.auth.models import User
from app.modules.documents import service as documents
from app.modules.documents.models import Document, DocumentChunk, DocumentFile
from tests.conftest import make_member, signed_in
from tests.pdfgen import make_pdf
from tests.test_documents import DOCS, POLICY, upload

pytestmark = pytest.mark.anyio


@pytest.fixture
async def admin(client: AsyncClient, org_a: User) -> AsyncClient:
    return await signed_in(client, org_a)


async def _count(db: AsyncSession, model: type) -> int:
    return await db.scalar(select(func.count()).select_from(model)) or 0


async def test_retry_only_from_failed(admin: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    ready = (await upload(admin, "ok.txt", b"Ready text.", "text/plain")).json()
    r = await admin.post(f"{DOCS}/{ready['id']}/retry")
    assert r.status_code == 409 and r.json()["code"] == "not_retryable"

    def boom(texts: list[str]) -> list[list[float]]:
        raise RuntimeError("transient")

    with monkeypatch.context() as m:
        m.setattr("app.modules.ingestion.pipeline.embed_passages", boom)
        failed = (await upload(admin, "policy.pdf", make_pdf(POLICY))).json()
    assert failed["status"] == "FAILED"
    r = await admin.post(f"{DOCS}/{failed['id']}/retry")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "READY" and r.json()["chunk_count"] == 3
    assert (await admin.get(f"{DOCS}/{failed['id']}")).json()["attempts"] == 2


async def test_stale_processing_reaped_to_failed(admin: AsyncClient, db: AsyncSession) -> None:
    fresh = (await upload(admin, "fresh.txt", b"Fresh text.", "text/plain")).json()
    stale = (await upload(admin, "stale.txt", b"Stale text.", "text/plain")).json()
    old = datetime.now(UTC) - timedelta(minutes=11)
    await db.execute(
        update(Document)
        .where(Document.id == stale["id"])
        .values(status="PROCESSING", updated_at=old)
    )
    await db.execute(update(Document).where(Document.id == fresh["id"]).values(status="PROCESSING"))
    await db.commit()
    items = {d["filename"]: d for d in (await admin.get(DOCS)).json()["items"]}
    assert items["stale.txt"]["status"] == "FAILED"
    assert items["stale.txt"]["error_message"] == "Processing was interrupted. Retry."
    assert items["fresh.txt"]["status"] == "PROCESSING"
    assert (await admin.post(f"{DOCS}/{stale['id']}/retry")).json()["status"] == "READY"


async def test_delete_removes_chunks(admin: AsyncClient, db: AsyncSession) -> None:
    doc = (await upload(admin, "policy.pdf", make_pdf(POLICY))).json()
    assert await _count(db, DocumentChunk) == 3
    r = await admin.delete(f"{DOCS}/{doc['id']}")
    assert r.status_code == 204
    assert await _count(db, DocumentChunk) == 0
    assert await _count(db, DocumentFile) == 0
    assert (await admin.get(f"{DOCS}/{doc['id']}")).status_code == 404
    assert (await admin.delete(f"{DOCS}/{doc['id']}")).status_code == 404


async def test_demo_seeded_doc_delete_forbidden(client: AsyncClient, db: AsyncSession) -> None:
    demo = await seed_demo(db)
    settings = get_settings()
    seeded = await documents.upload(
        db, demo.org.id, demo.admin.id, "seeded.txt", b"Seeded policy.", settings, seeded=True
    )
    other = await documents.upload(
        db, demo.org.id, demo.admin.id, "other.txt", b"Not seeded.", settings
    )
    await client.post("/api/v1/auth/demo", json={"role": "ADMIN"})
    client.headers["X-CSRF-Token"] = client.cookies["helix_csrf"]
    r = await client.delete(f"{DOCS}/{seeded.id}")
    assert r.status_code == 403 and r.json()["code"] == "demo_restricted"
    assert (await client.delete(f"{DOCS}/{other.id}")).status_code == 204


async def test_employee_cannot_delete_or_retry_403(
    client: AsyncClient, org_a: User, db: AsyncSession
) -> None:
    await signed_in(client, org_a)
    doc = (await upload(client, "a.txt", b"Text.", "text/plain")).json()
    client.cookies.clear()
    employee = await make_member(db, "Org A2", "emp@a2.test", role="EMPLOYEE")
    await db.execute(
        update(User).where(User.id == employee.id).values(organization_id=org_a.organization_id)
    )
    await db.commit()
    await signed_in(client, employee)
    assert (await client.get(f"{DOCS}/{doc['id']}")).status_code == 200
    for r in (
        await client.delete(f"{DOCS}/{doc['id']}"),
        await client.post(f"{DOCS}/{doc['id']}/retry"),
    ):
        assert r.status_code == 403 and r.json()["code"] == "forbidden"


@pytest.mark.parametrize("role", ["ADMIN", "EMPLOYEE"])
async def test_demo_user_cannot_upload_403(
    client: AsyncClient, db: AsyncSession, role: str
) -> None:
    await client.post("/api/v1/auth/demo", json={"role": role})
    client.headers["X-CSRF-Token"] = client.cookies["helix_csrf"]
    r = await upload(client, "visitor.txt", b"Visitor content.", "text/plain")
    assert r.status_code == 403
    assert r.json()["code"] == ("demo_restricted" if role == "ADMIN" else "forbidden")
    assert await _count(db, Document) == 0
