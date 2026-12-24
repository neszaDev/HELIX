import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.infrastructure.embeddings import embed_passages
from app.infrastructure.storage import get_file
from app.modules.documents.models import Document, DocumentChunk
from app.modules.ingestion.chunk import Chunk, chunk
from app.modules.ingestion.extract import ExtractError, extract
from app.modules.ingestion.normalize import normalize

log = logging.getLogger("helix.ingestion")
NO_TEXT_PDF = "No extractable text (scanned PDF?)"
NO_TEXT = "The document has no text."
GENERIC_FAILURE = "Ingestion failed. Retry the document."
# Keeps ingestion inside the 120 s proxy budget (embedding runs at roughly 10 chunks/s).
MAX_CHUNKS = 600
TOO_MANY_CHUNKS = (
    f"This document is too long to index (over {MAX_CHUNKS} passages). Split it into smaller files."
)


@dataclass(frozen=True, slots=True)
class IngestResult:
    status: str
    chunk_count: int
    error: str | None


def _prepare(data: bytes, mime: str, size: int, overlap: int) -> list[Chunk]:
    chunks = chunk(normalize(extract(data, mime)), size, overlap)
    if not chunks:
        raise ExtractError(NO_TEXT_PDF if mime == "application/pdf" else NO_TEXT)
    if len(chunks) > MAX_CHUNKS:
        raise ExtractError(
            f"This document is too long to index (over {MAX_CHUNKS} passages). "
            "Split it into smaller files."
        )
    return chunks


async def ingest(db: AsyncSession, org_id: uuid.UUID, doc_id: uuid.UUID) -> IngestResult:
    """extract → normalise → chunk → embed → store. Commits PROCESSING first, then the outcome."""
    settings = get_settings()
    doc = await db.scalar(
        select(Document).where(Document.id == doc_id, Document.organization_id == org_id)
    )
    if doc is None:
        raise LookupError(doc_id)
    doc.status, doc.error_message, doc.attempts = "PROCESSING", None, doc.attempts + 1
    await db.commit()
    try:
        data = await get_file(db, doc.id)
        await db.commit()  # release the connection while CPU-bound work runs
        chunks = await run_in_threadpool(
            _prepare, data, doc.mime_type, settings.chunk_tokens, settings.chunk_overlap
        )
        vectors = await run_in_threadpool(embed_passages, [c.text for c in chunks])
        await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
        db.add_all(
            DocumentChunk(
                document_id=doc.id,
                organization_id=org_id,
                chunk_index=c.index,
                page_number=c.page,
                content=c.text,
                token_count=c.token_count,
                embedding=v,
                embedding_model=settings.embedding_model,
            )
            for c, v in zip(chunks, vectors, strict=True)
        )
        doc.status, doc.chunk_count = "READY", len(chunks)
        await db.commit()
        return IngestResult("READY", len(chunks), None)
    except ExtractError as exc:
        message = str(exc)
    except Exception as exc:
        # Type only: messages from parsers and the model can quote document text.
        log.warning("ingestion failed document=%s error=%s", doc_id, type(exc).__name__)
        message = GENERIC_FAILURE
    await db.rollback()
    doc = await db.get(Document, doc_id)
    if doc is None:  # deleted while it was being ingested; callers then answer 404
        return IngestResult("DELETED", 0, None)
    doc.status, doc.error_message, doc.chunk_count = "FAILED", message, 0
    await db.commit()
    return IngestResult("FAILED", 0, message)
