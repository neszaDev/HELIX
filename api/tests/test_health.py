import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.anyio


async def test_health_ok(client: AsyncClient) -> None:
    r = await client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_ready_reports_db(client: AsyncClient) -> None:
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": "ok", "migrations": "head"}


async def test_ready_503_when_db_unreachable(client_bad_db: AsyncClient) -> None:
    r = await client_bad_db.get("/api/v1/health/ready")
    assert r.status_code == 503
    assert r.json() == {"status": "error", "db": "error"}


async def test_request_id_echoed(client: AsyncClient) -> None:
    rid = "6f1c2b9e-1d4a-4c1e-9a77-0b0c3f2d9e11"
    r = await client.get("/api/v1/health", headers={"X-Request-ID": rid})
    assert r.headers["x-request-id"] == rid


async def test_request_id_rejects_non_uuid(client: AsyncClient) -> None:
    r = await client.get("/api/v1/health", headers={"X-Request-ID": "abc"})
    generated = r.headers["x-request-id"]
    assert generated != "abc"
    uuid.UUID(generated)


@pytest.mark.parametrize(
    "spoofed",
    [
        "-" * 6000 + "6f1c2b9e1d4a4c1e9a770b0c3f2d9e11",
        "{{{urn:uuid:6f1c2b9e-1d4a-4c1e-9a77-0b0c3f2d9e11}}}",
        "6f1c2b9e1d4a4c1e9a770b0c3f2d9e11",
    ],
)
async def test_request_id_rejects_non_canonical(client: AsyncClient, spoofed: str) -> None:
    r = await client.get("/api/v1/health", headers={"X-Request-ID": spoofed})
    generated = r.headers["x-request-id"]
    assert len(generated) == 36
    assert generated != "6f1c2b9e-1d4a-4c1e-9a77-0b0c3f2d9e11"


async def test_docs_hidden_by_default(client: AsyncClient) -> None:
    assert (await client.get("/api/docs")).status_code == 404


async def test_docs_enabled_by_setting(client_with_docs: AsyncClient) -> None:
    assert (await client_with_docs.get("/api/docs")).status_code == 200
