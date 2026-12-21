import base64
import binascii
import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.errors import ApiError
from app.infrastructure.storage import put_file
from app.modules.auth.models import Organization
from app.modules.documents.models import Document, DocumentChunk
from app.modules.documents.validation import validate_upload
from app.modules.ingestion.pipeline import ingest

DUPLICATE = "This file is already in the knowledge base."
STALE_AFTER = timedelta(minutes=10)
INTERRUPTED = "Processing was interrupted. Retry."


async def reap_stale(db: AsyncSession, org_id: uuid.UUID) -> int:
    """Mark ingestion a crashed request left PENDING/PROCESSING as FAILED, so it can be retried."""
    result = await db.execute(
        update(Document)
        .where(
            Document.organization_id == org_id,
            Document.status.in_(["PENDING", "PROCESSING"]),
            Document.updated_at < datetime.now(UTC) - STALE_AFTER,
        )
        .values(status="FAILED", error_message=INTERRUPTED)
    )
    await db.commit()
    return int(getattr(result, "rowcount", 0) or 0)


async def get_document(db: AsyncSession, org_id: uuid.UUID, doc_id: uuid.UUID) -> Document:
    doc = await db.scalar(
        select(Document).where(Document.id == doc_id, Document.organization_id == org_id)
    )
    if doc is None:
        raise ApiError(404, "not_found", "Document not found.")
    return doc


async def upload(
    db: AsyncSession,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    filename: str,
    data: bytes,
    settings: Settings,
    *,
    seeded: bool = False,
) -> Document:
    valid = await run_in_threadpool(validate_upload, filename, data, settings)
    checksum = hashlib.sha256(data).hexdigest()
    # Bumping the org's counter row-locks it until commit: one upload per org at a time, so the
    # duplicate check below is race-free and DOC numbers are never reused, even after deletes.
    number = await db.scalar(
        update(Organization)
        .where(Organization.id == org_id)
        .values(last_doc_number=Organization.last_doc_number + 1)
        .returning(Organization.last_doc_number)
    )
    same = select(Document.id).where(
        Document.organization_id == org_id, Document.checksum == checksum
    )
    if await db.scalar(same) is not None:
        await db.rollback()
        raise ApiError(409, "duplicate_document", DUPLICATE)
    doc = Document(
        organization_id=org_id,
        created_by=user_id,
        doc_number=number,
        filename=valid.safe_name,
        mime_type=valid.mime,
        size_bytes=len(data),
        checksum=checksum,
        status="PENDING",
        page_count=valid.page_count,
        is_seeded=seeded,
    )
    db.add(doc)
    try:
        await db.flush()
        await put_file(db, doc.id, data)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ApiError(409, "duplicate_document", DUPLICATE) from None
    await ingest(db, org_id, doc.id)
    return await get_document(db, org_id, doc.id)


async def retry(db: AsyncSession, org_id: uuid.UUID, doc_id: uuid.UUID) -> Document:
    await reap_stale(db, org_id)
    await get_document(db, org_id, doc_id)
    # Claim atomically so two clicks cannot ingest twice.
    claimed = await db.scalar(
        update(Document)
        .where(
            Document.id == doc_id, Document.organization_id == org_id, Document.status == "FAILED"
        )
        .values(status="PROCESSING")
        .returning(Document.id)
    )
    await db.commit()
    if claimed is None:
        raise ApiError(409, "not_retryable", "Only failed documents can be retried.")
    await ingest(db, org_id, doc_id)
    db.expire_all()
    return await get_document(db, org_id, doc_id)


async def delete_document(db: AsyncSession, org_id: uuid.UUID, doc_id: uuid.UUID) -> None:
    doc = await get_document(db, org_id, doc_id)
    if doc.is_seeded:
        raise ApiError(403, "demo_restricted", "Demo documents cannot be deleted.")
    # Chunks and the file row go with it (ON DELETE CASCADE).
    await db.execute(delete(Document).where(Document.id == doc.id))
    await db.commit()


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
    await reap_stale(db, org_id)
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
