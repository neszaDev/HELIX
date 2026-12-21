import uuid
from datetime import datetime

from pydantic import BaseModel, computed_field


class DocumentOut(BaseModel):
    id: uuid.UUID
    filename: str
    mime_type: str
    size_bytes: int
    status: str
    page_count: int | None
    chunk_count: int
    error_message: str | None
    created_at: datetime
    doc_number: int

    @computed_field  # type: ignore[prop-decorator]
    @property
    def code(self) -> str:
        return f"DOC-{self.doc_number:02d}"


class DocumentDetail(DocumentOut):
    created_by: uuid.UUID | None
    attempts: int


class DocumentPage(BaseModel):
    items: list[DocumentOut]
    next_cursor: str | None


class ChunkOut(BaseModel):
    id: uuid.UUID
    chunk_index: int
    page_number: int | None
    content: str
    token_count: int
