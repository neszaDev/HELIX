import uuid
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response
from starlette.datastructures import UploadFile

from app.core.deps import AdminUser, CurrentUser, Db
from app.core.errors import ApiError
from app.infrastructure.storage import get_file
from app.modules.documents import service
from app.modules.documents.schemas import ChunkOut, DocumentDetail, DocumentOut, DocumentPage

router = APIRouter(prefix="/documents", tags=["documents"])
MULTIPART_SLACK = 64 * 1024
_UPLOAD_SCHEMA = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


def _too_large(max_mb: int) -> ApiError:
    return ApiError(413, "file_too_large", f"Files can be at most {max_mb} MB.")


@router.post("", status_code=201, openapi_extra=_UPLOAD_SCHEMA)
async def upload(ctx: AdminUser, request: Request, db: Db) -> DocumentOut:
    # The form is parsed here, after auth and CSRF, never for anonymous callers.
    if ctx.is_demo:
        # The demo org is shared by every visitor, so its knowledge base stays read-only.
        raise ApiError(403, "demo_restricted", "The demo knowledge base is read-only.")
    settings = request.app.state.settings
    cap = settings.max_upload_mb * 1024 * 1024
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > cap + MULTIPART_SLACK:
        raise _too_large(settings.max_upload_mb)
    async with request.form(max_files=1, max_fields=0) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise ApiError(422, "validation_error", "Attach the document as the `file` field.")
        data = await file.read(cap + 1)
        name = file.filename or "document"
    doc = await service.upload(db, ctx.org_id, ctx.user_id, name, data, settings)
    return DocumentOut.model_validate(doc, from_attributes=True)


@router.get("")
async def list_documents(
    ctx: CurrentUser,
    db: Db,
    status: Literal["PENDING", "PROCESSING", "READY", "FAILED"] | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> DocumentPage:
    rows, next_cursor = await service.list_documents(
        db, ctx.org_id, status=status, q=q, cursor=cursor, limit=limit
    )
    items = [DocumentOut.model_validate(d, from_attributes=True) for d in rows]
    return DocumentPage(items=items, next_cursor=next_cursor)


@router.get("/{doc_id}")
async def get_document(doc_id: uuid.UUID, ctx: CurrentUser, db: Db) -> DocumentDetail:
    await service.reap_stale(db, ctx.org_id)
    doc = await service.get_document(db, ctx.org_id, doc_id)
    return DocumentDetail.model_validate(doc, from_attributes=True)


@router.get("/{doc_id}/chunks")
async def list_chunks(
    doc_id: uuid.UUID, ctx: CurrentUser, db: Db, page: int | None = None
) -> list[ChunkOut]:
    chunks = await service.list_chunks(db, ctx.org_id, doc_id, page)
    return [ChunkOut.model_validate(c, from_attributes=True) for c in chunks]


@router.get("/{doc_id}/file")
async def download(doc_id: uuid.UUID, ctx: CurrentUser, db: Db) -> Response:
    doc = await service.get_document(db, ctx.org_id, doc_id)
    fallback = "".join(
        c if c.isascii() and (c.isalnum() or c in "._- ") else "_" for c in doc.filename
    )
    disposition = f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(doc.filename)}"
    return Response(
        await get_file(db, doc.id),
        media_type=doc.mime_type,
        headers={"Content-Disposition": disposition, "X-Content-Type-Options": "nosniff"},
    )


@router.post("/{doc_id}/retry")
async def retry(doc_id: uuid.UUID, ctx: AdminUser, db: Db) -> DocumentOut:
    doc = await service.retry(db, ctx.org_id, doc_id)
    return DocumentOut.model_validate(doc, from_attributes=True)


@router.delete("/{doc_id}", status_code=204)
async def delete(doc_id: uuid.UUID, ctx: AdminUser, db: Db) -> Response:
    await service.delete_document(db, ctx.org_id, doc_id)
    return Response(status_code=204)
