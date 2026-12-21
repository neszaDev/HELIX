import json
import logging

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.anyio


async def test_404_is_problem_json(client: AsyncClient) -> None:
    r = await client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    assert body["code"] == "not_found"
    assert body["status"] == 404
    assert body["request_id"] == r.headers["x-request-id"]


async def test_unhandled_error_is_problem_without_details(app_with_boom: AsyncClient) -> None:
    r = await app_with_boom.get("/boom")
    assert r.status_code == 500
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "internal_error"
    assert "secret-internal" not in r.text


async def test_access_log_is_json_line(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="helix.access")
    r = await client.get("/api/v1/health")
    records = [rec for rec in caplog.records if rec.name == "helix.access"]
    assert len(records) == 1
    line = json.loads(records[0].getMessage())
    assert line["request_id"] == r.headers["x-request-id"]
    assert line["method"] == "GET"
    assert line["path"] == "/api/v1/health"
    assert line["status"] == 200
    assert isinstance(line["latency_ms"], int)
