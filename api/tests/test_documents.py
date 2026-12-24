import asyncio
import logging
from collections.abc import Callable

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import User
from app.modules.documents.models import DocumentChunk
from tests.conftest import make_member, signed_in
from tests.pdfgen import cyclic_pdf, make_pdf, no_pages_pdf

pytestmark = pytest.mark.anyio
DOCS = "/api/v1/documents"
POLICY = [
    "Returns. Opened boxes of floor tiles can be returned within thirty days with a receipt.",
    "Delivery. Orders above 500 euros ship free to sites within 40 km of a branch.",
    "Storage. Keep cement bags dry and off the ground on pallets.",
]


async def upload(
    client: AsyncClient, name: str, data: bytes, ctype: str = "application/pdf"
) -> Response:
    return await client.post(DOCS, files={"file": (name, data, ctype)})


@pytest.fixture
async def admin(client: AsyncClient, org_a: User) -> AsyncClient:
    return await signed_in(client, org_a)


async def test_upload_pdf_ready_with_chunks(admin: AsyncClient, db: AsyncSession) -> None:
    r = await upload(admin, "policy.pdf", make_pdf(POLICY))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "READY" and body["code"] == "DOC-01"
    assert body["chunk_count"] == 3 and body["page_count"] == 3 and body["error_message"] is None
    rows = (await db.scalars(select(DocumentChunk).order_by(DocumentChunk.chunk_index))).all()
    assert [c.page_number for c in rows] == [1, 2, 3]
    assert all(
        len(c.embedding) == 384 and c.embedding_model == "BAAI/bge-small-en-v1.5" for c in rows
    )
    second = await upload(admin, "notes.txt", b"Trade counter opens at 7am.", "text/plain")
    assert second.json()["code"] == "DOC-02"


async def test_upload_txt_ready(admin: AsyncClient) -> None:
    body = "Opening hours: 7am\u20136pm, café.".encode()
    r = await upload(admin, "hours.txt", body, "text/plain")
    assert r.status_code == 201
    assert r.json()["status"] == "READY" and r.json()["page_count"] is None


@pytest.mark.parametrize("name", ["setup.pdf", "setup.txt"])
async def test_upload_rejects_renamed_exe(admin: AsyncClient, name: str) -> None:
    r = await upload(admin, name, b"MZ\x90\x00\x03\x00\x00\x00\x04\x00" + b"\x00" * 100)
    assert r.status_code == 400
    assert r.json()["code"] == "unsupported_file"


async def test_upload_rejects_extension_mismatch(admin: AsyncClient) -> None:
    r = await upload(admin, "policy.docx", make_pdf(POLICY))
    assert r.status_code == 400 and r.json()["code"] == "unsupported_file"


async def test_upload_rejects_oversize_413(admin: AsyncClient) -> None:
    r = await upload(admin, "big.txt", b"a" * (4 * 1024 * 1024 + 1), "text/plain")
    assert r.status_code == 413
    assert r.json()["code"] == "file_too_large"


async def test_upload_rejects_encrypted_pdf(admin: AsyncClient) -> None:
    r = await upload(admin, "locked.pdf", make_pdf(POLICY, encrypt="pw"))
    assert r.status_code == 400
    assert r.json()["code"] == "unsupported_file"
    assert "Password-protected" in r.json()["detail"]


async def test_upload_rejects_empty_400(admin: AsyncClient) -> None:
    for data in (b"", b"  \n\t "):
        r = await upload(admin, "empty.txt", data, "text/plain")
        assert r.status_code == 400
        assert r.json()["code"] == "empty_document"


async def test_upload_requires_file_field(admin: AsyncClient) -> None:
    r = await admin.post(DOCS, files={"other": ("a.txt", b"x", "text/plain")})
    assert r.status_code == 422


async def test_duplicate_upload_409(admin: AsyncClient) -> None:
    data = make_pdf(POLICY)
    assert (await upload(admin, "a.pdf", data)).status_code == 201
    r = await upload(admin, "copy.pdf", data)
    assert r.status_code == 409
    assert r.json()["code"] == "duplicate_document"


async def test_concurrent_duplicate_upload_one_wins(admin: AsyncClient) -> None:
    data = make_pdf(POLICY)
    results = await asyncio.gather(upload(admin, "a.pdf", data), upload(admin, "b.pdf", data))
    assert sorted(r.status_code for r in results) == [201, 409]


async def test_ingest_scanned_pdf_fails_cleanly(admin: AsyncClient) -> None:
    r = await upload(admin, "scan.pdf", make_pdf(["", ""], text_layer=False))
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "FAILED" and body["chunk_count"] == 0
    assert body["error_message"] == "No extractable text (scanned PDF?)"


async def test_ingest_failure_leaves_no_chunks(
    admin: AsyncClient,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def boom(texts: list[str]) -> list[list[float]]:
        raise RuntimeError("onnx exploded")

    monkeypatch.setattr("app.modules.ingestion.pipeline.embed_passages", boom)
    with caplog.at_level(logging.DEBUG):
        r = await upload(admin, "policy.pdf", make_pdf(POLICY))
    body = r.json()
    assert body["status"] == "FAILED"
    assert body["error_message"] == "Ingestion failed. Retry the document."
    assert (await db.scalar(select(func.count()).select_from(DocumentChunk))) == 0
    assert "floor tiles" not in caplog.text and "onnx exploded" not in caplog.text


async def test_employee_cannot_upload_403(client: AsyncClient, db: AsyncSession) -> None:
    employee = await make_member(db, "Org E", "emp@e.test", role="EMPLOYEE")
    await signed_in(client, employee)
    r = await upload(client, "a.pdf", make_pdf(POLICY))
    assert r.status_code == 403 and r.json()["code"] == "forbidden"
    assert (await client.get(DOCS)).status_code == 200


async def test_upload_requires_csrf(admin: AsyncClient) -> None:
    admin.headers.pop("X-CSRF-Token")
    r = await upload(admin, "a.pdf", make_pdf(POLICY))
    assert r.status_code == 403 and r.json()["code"] == "csrf_failed"


async def test_list_documents_paginates_and_filters(admin: AsyncClient) -> None:
    for i in range(3):
        await upload(admin, f"note-{i}.txt", f"Note number {i}.".encode(), "text/plain")
    await upload(admin, "scan.pdf", make_pdf([""], text_layer=False))
    page1 = (await admin.get(DOCS, params={"limit": 2})).json()
    assert [d["filename"] for d in page1["items"]] == ["scan.pdf", "note-2.txt"]
    page2 = (await admin.get(DOCS, params={"limit": 2, "cursor": page1["next_cursor"]})).json()
    assert [d["filename"] for d in page2["items"]] == ["note-1.txt", "note-0.txt"]
    assert page2["next_cursor"] is None
    ready = (await admin.get(DOCS, params={"status": "READY"})).json()["items"]
    assert len(ready) == 3
    assert [
        d["filename"] for d in (await admin.get(DOCS, params={"q": "NOTE-1"})).json()["items"]
    ] == ["note-1.txt"]
    assert (await admin.get(DOCS, params={"q": "%"})).json()["items"] == []
    assert (await admin.get(DOCS, params={"cursor": "garbage"})).status_code == 400
    assert (await admin.get(DOCS, params={"status": "NOPE"})).status_code == 422


async def test_get_document_and_chunks_by_page(admin: AsyncClient, org_a: User) -> None:
    doc = (await upload(admin, "policy.pdf", make_pdf(POLICY))).json()
    detail = (await admin.get(f"{DOCS}/{doc['id']}")).json()
    assert detail["created_by"] == str(org_a.id) and detail["attempts"] == 1
    chunks = (await admin.get(f"{DOCS}/{doc['id']}/chunks", params={"page": 2})).json()
    assert len(chunks) == 1 and chunks[0]["page_number"] == 2
    assert "40 km" in chunks[0]["content"] and chunks[0]["token_count"] > 0


async def test_download_filename_header_is_safe(admin: AsyncClient) -> None:
    hostile = '../../etc/evil\r\nX-Injected: 1 "quo;te" ünï.txt'
    r = await upload(admin, hostile, b"Plain text body.", "text/plain")
    assert r.status_code == 201, r.text
    doc = r.json()
    assert (
        "/" not in doc["filename"] and "\r" not in doc["filename"] and "\n" not in doc["filename"]
    )
    f = await admin.get(f"{DOCS}/{doc['id']}/file")
    assert f.status_code == 200 and f.content == b"Plain text body."
    disposition = f.headers["content-disposition"]
    assert disposition.startswith("attachment;") and "filename*=UTF-8''" in disposition
    assert "\r" not in disposition and "\n" not in disposition and "x-injected" not in f.headers
    assert f.headers["x-content-type-options"] == "nosniff"


async def test_cross_org_document_404(client: AsyncClient, org_a: User, org_b: User) -> None:
    await signed_in(client, org_b)
    doc = (await upload(client, "b.pdf", make_pdf(POLICY))).json()
    client.cookies.clear()
    await signed_in(client, org_a)
    for path in ("", "/chunks", "/file"):
        r = await client.get(f"{DOCS}/{doc['id']}{path}")
        assert r.status_code == 404, path
        assert r.json()["code"] == "not_found"
    assert (await client.get(DOCS)).json()["items"] == []


@pytest.mark.parametrize("builder", [cyclic_pdf, no_pages_pdf])
async def test_upload_rejects_malformed_pdf_400(
    admin: AsyncClient, builder: Callable[[], bytes]
) -> None:
    r = await upload(admin, "broken.pdf", builder())
    assert r.status_code == 400
    assert r.json()["code"] == "unsupported_file"


async def test_ingest_too_many_chunks_fails_cleanly(
    admin: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.modules.ingestion.pipeline.MAX_CHUNKS", 2)
    body = (await upload(admin, "policy.pdf", make_pdf(POLICY))).json()
    assert body["status"] == "FAILED" and body["chunk_count"] == 0
    assert "too long" in body["error_message"]


async def test_ingest_releases_db_connection_during_cpu_work(
    admin: AsyncClient, monkeypatch: pytest.MonkeyPatch, migrated_test_db: str
) -> None:
    from app.modules.ingestion import pipeline

    seen: list[int] = []
    original = pipeline._prepare

    def spy(*args: object) -> object:
        eng = create_engine(migrated_test_db)
        with eng.connect() as conn:
            seen.append(
                conn.execute(
                    text(
                        "select count(*) from pg_stat_activity where datname = current_database() "
                        "and state = 'idle in transaction'"
                    )
                ).scalar_one()
            )
        eng.dispose()
        return original(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(pipeline, "_prepare", spy)
    assert (await upload(admin, "policy.pdf", make_pdf(POLICY))).json()["status"] == "READY"
    assert seen == [0]


async def test_doc_numbers_never_reused(admin: AsyncClient) -> None:
    first = (await upload(admin, "a.txt", b"First.", "text/plain")).json()
    second = (await upload(admin, "b.txt", b"Second.", "text/plain")).json()
    assert (first["code"], second["code"]) == ("DOC-01", "DOC-02")
    assert (await admin.delete(f"{DOCS}/{second['id']}")).status_code == 204
    assert (await upload(admin, "c.txt", b"Third.", "text/plain")).json()["code"] == "DOC-03"


# Brief §9 M2: a document deleted while it was being ingested made the upload return 500.
async def test_a_document_deleted_mid_ingestion_returns_404_not_500(
    admin: AsyncClient, monkeypatch: pytest.MonkeyPatch, migrated_test_db: str
) -> None:
    from app.modules.ingestion import pipeline

    original = pipeline.embed_passages

    def delete_then_embed(texts: list[str]) -> list[list[float]]:
        eng = create_engine(migrated_test_db)
        with eng.begin() as conn:
            conn.execute(text("delete from documents where filename = 'gone.pdf'"))
        eng.dispose()
        return original(texts)

    monkeypatch.setattr(pipeline, "embed_passages", delete_then_embed)
    r = await upload(admin, "gone.pdf", make_pdf(POLICY))
    assert r.status_code == 404, r.text


# Brief §9 M2: a name over 200 characters was cut through its extension, so a valid PDF was
# rejected as an unsupported file.
def test_safe_filename_keeps_the_extension_of_a_long_name() -> None:
    from app.modules.documents.validation import safe_filename

    name = safe_filename("a" * 300 + ".PDF")
    assert len(name) == 200 and name.endswith(".PDF") and name.startswith("a")
    assert safe_filename("b" * 250) == "b" * 200  # no suffix: plain cut


async def test_a_long_pdf_name_uploads(admin: AsyncClient) -> None:
    r = await upload(admin, "p" * 240 + ".pdf", make_pdf(POLICY))
    assert r.status_code == 201, r.text
    assert r.json()["filename"].endswith(".pdf")
