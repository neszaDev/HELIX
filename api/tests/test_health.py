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
    assert r.json() == {"status": "ok", "db": "ok"}


async def test_ready_503_when_db_unreachable(client_bad_db: AsyncClient) -> None:
    r = await client_bad_db.get("/api/v1/health/ready")
    assert r.status_code == 503
    assert r.json() == {"status": "error", "db": "error"}


async def test_request_id_echoed(client: AsyncClient) -> None:
    rid = "6f1c2b9e-1d4a-4c1e-9a77-0b0c3f2d9e11"
    r = await client.get("/api/v1/health", headers={"X-Request-ID": rid})
    assert r.headers["x-request-id"] == rid


async def test_request_id_rejects_non_uuid(client: AsyncClient) -> None:
    r = await client.get("/api/v1/health", headers={"X-Request-ID": 'abc\n{"admin":true}'[:3]})
    generated = r.headers["x-request-id"]
    assert generated != "abc"
    uuid.UUID(generated)
