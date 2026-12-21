"""File bytes live in Postgres (`document_files`, ADR-0008); an object store is future work."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.documents.models import DocumentFile


async def put_file(db: AsyncSession, document_id: uuid.UUID, data: bytes) -> None:
    db.add(DocumentFile(document_id=document_id, content=data))


async def get_file(db: AsyncSession, document_id: uuid.UUID) -> bytes:
    return (await db.get_one(DocumentFile, document_id)).content
