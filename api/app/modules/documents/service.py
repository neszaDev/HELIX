import base64
import binascii
import hashlib
import uuid
from datetime import datetime

from sqlalchemy import func, select, text, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.deps import AuthContext
from app.core.errors import ApiError
from app.infrastructure.storage import put_file
from app.modules.documents.models import Document, DocumentChunk
from app.modules.documents.validation import validate_upload
from app.modules.ingestion.pipeline import ingest

DUPLICATE = "This file is already in the knowledge base."


async def get_document(db: AsyncSession, org_id: uuid.UUID, doc_id: uuid.UUID) -> Document:
    doc = await db.scalar(
        select(Document).where(Document.id == doc_id, Document.organization_id == org_id)
    )
    if doc is None:
        raise ApiError(404, "not_found", "Document not found.")
    return doc


async def upload(
    db: AsyncSession, ctx: AuthContext, filename: str, data: bytes, settings: Settings
) -> Document:
    valid = await run_in_threadpool(validate_upload, filename, data, settings)
    checksum = hashlib.sha256(data).hexdigest()
    # One upload per org at a time between here and commit: serialises doc_number and duplicates.
    await db.execute(
        text("select pg_advisory_xact_lock(hashtext('documents:' || :org))"),
        {"org": str(ctx.org_id)},
    )
    same = select(Document.id).where(
        Document.organization_id == ctx.org_id, Document.checksum == checksum
    )
    if await db.scalar(same) is not None:
        raise ApiError(409, "duplicate_document", DUPLICATE)
    last = select(func.max(Document.doc_number)).where(Document.organization_id == ctx.org_id)
    doc = Document(
        organization_id=ctx.org_id,
        created_by=ctx.user_id,
        doc_number=(await db.scalar(last) or 0) + 1,
        filename=valid.safe_name,
        mime_type=valid.mime,
        size_bytes=len(data),
        checksum=checksum,
        status="PENDING",
        page_count=valid.page_count,
    )
    db.add(doc)
    try:
        await db.flush()
        await put_file(db, doc.id, data)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ApiError(409, "duplicate_document", DUPLICATE) from None
    await ingest(db, ctx.org_id, doc.id)
    return await get_document(db, ctx.org_id, doc.id)


def _encode_cursor(doc: Document) -> str:
    raw = f"{doc.created_at.isoformat()}|{doc.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        created, ident = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        return datetime.fromisoformat(created), uuid.UUID(ident)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise ApiError(400, "bad_request", "Invalid cursor.") from None


async def list_documents(
    db: AsyncSession,
    org_id: uuid.UUID,
    *,
    status: str | None,
    q: str | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[Document], str | None]:
    stmt = select(Document).where(Document.organization_id == org_id)
    if status:
        stmt = stmt.where(Document.status == status)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(Document.filename.ilike(f"%{escaped}%", escape="\\"))
    if cursor:
        stmt = stmt.where(tuple_(Document.created_at, Document.id) < _decode_cursor(cursor))
    rows = list(
        await db.scalars(
            stmt.order_by(Document.created_at.desc(), Document.id.desc()).limit(limit + 1)
        )
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, _encode_cursor(rows[-1]) if more else None


async def list_chunks(
    db: AsyncSession, org_id: uuid.UUID, doc_id: uuid.UUID, page: int | None
) -> list[DocumentChunk]:
    await get_document(db, org_id, doc_id)
    stmt = select(DocumentChunk).where(
        DocumentChunk.document_id == doc_id, DocumentChunk.organization_id == org_id
    )
    if page is not None:
        stmt = stmt.where(DocumentChunk.page_number == page)
    return list(await db.scalars(stmt.order_by(DocumentChunk.chunk_index)))
