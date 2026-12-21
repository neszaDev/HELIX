import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.seed import DEMO_DOCS_DIR, demo_document_files, seed_demo, seed_demo_documents
from app.modules.documents.models import Document

pytestmark = pytest.mark.anyio


def test_demo_docs_are_labelled_synthetic() -> None:
    files = sorted(DEMO_DOCS_DIR.glob("*.txt"))
    assert len(files) == 8
    for path in files:
        assert "Synthetic demo document." in path.read_text()[:300], path.name


def test_demo_document_files_render_pdfs() -> None:
    files = dict(demo_document_files())
    assert files["01-returns-and-refunds.pdf"].startswith(b"%PDF-")
    assert files["06-warranty-and-claims.txt"].startswith(b"Synthetic demo document.")


async def test_seed_demo_documents_ready_and_idempotent(db: AsyncSession) -> None:
    demo = await seed_demo(db)
    assert await seed_demo_documents(db, demo) == 8
    assert await seed_demo_documents(db, demo) == 0
    docs = (await db.scalars(select(Document).order_by(Document.doc_number))).all()
    assert len(docs) == 8
    assert all(d.status == "READY" and d.is_seeded and d.chunk_count > 0 for d in docs)
    assert docs[0].filename == "01-returns-and-refunds.pdf" and docs[0].page_count == 3
    assert all(d.organization_id == demo.org.id and d.created_by == demo.admin.id for d in docs)
