import uuid
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.infrastructure.embeddings import embed_query
from app.modules.documents.models import Document, DocumentChunk
from app.modules.documents.schemas import doc_code

EF_SEARCH = 40


@dataclass(frozen=True, slots=True)
class Retrieved:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    code: str  # DOC-nn
    page: int | None
    filename: str
    text: str
    score: float  # cosine similarity, higher is closer


async def retrieve(db: AsyncSession, org_id: uuid.UUID, query: str, k: int) -> list[Retrieved]:
    """Top-k chunks of the org's READY documents by cosine similarity, best first."""
    vector = await run_in_threadpool(embed_query, query)
    # Iterative scan keeps HNSW returning rows until k survive the org/status filter.
    await db.execute(text(f"SET LOCAL hnsw.ef_search = {max(EF_SEARCH, k)}"))
    await db.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    distance = DocumentChunk.embedding.cosine_distance(vector)
    rows = await db.execute(
        select(
            DocumentChunk.id,
            DocumentChunk.document_id,
            Document.doc_number,
            DocumentChunk.page_number,
            Document.filename,
            DocumentChunk.content,
            distance.label("distance"),
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.organization_id == org_id,
            Document.organization_id == org_id,
            Document.status == "READY",
        )
        .order_by(distance)
        .limit(k)
    )
    found = [
        Retrieved(
            r.id,
            r.document_id,
            doc_code(r.doc_number),
            r.page_number,
            r.filename,
            r.content,
            1.0 - float(r.distance),
        )
        for r in rows
    ]
    return sorted(found, key=lambda r: r.score, reverse=True)  # relaxed_order may be out of order
