import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.ratelimit import hit, peek
from app.infrastructure.llm.breaker import LlmBreaker
from app.main import create_app
from app.modules.agent.models import AgentRun
from app.modules.auth.models import User
from tests.conftest import make_member, signed_in
from tests.test_chat_api import ask, new_conversation

pytestmark = pytest.mark.anyio
API = "/api/v1"


async def _trip_fake(db: AsyncSession) -> None:
    until = datetime.now(UTC) + timedelta(hours=1)
    db.add(LlmBreaker(provider="fake", model="fake", open_until=until, reason="rate_limited"))
    await db.commit()


async def test_peek_counts_without_incrementing(db: AsyncSession) -> None:
    assert await peek(db, "user:x:runs:day", timedelta(days=1)) == 0
    await hit(db, "user:x:runs:day", timedelta(days=1), 10)
    assert await peek(db, "user:x:runs:day", timedelta(days=1)) == 1
    assert await peek(db, "user:x:runs:day", timedelta(days=1)) == 1


async def test_settings_ai_never_returns_keys(app_settings: Settings, org_a: User) -> None:
    settings = app_settings.model_copy(update={"groq_api_key": SecretStr("gsk_test_secret")})
    async with AsyncClient(
        transport=ASGITransport(app=create_app(settings)), base_url="http://test"
    ) as c:
        await signed_in(c, org_a)
        r = await c.get(f"{API}/settings/ai")
    assert r.status_code == 200, r.text
    assert "gsk_test_secret" not in r.text and "key" not in r.text.lower()
    body = r.json()
    assert body["active_provider"] == "fake"
    assert body["providers"][0] == {
        "name": "fake/fake",
        "configured": True,
        "healthy": True,
        "circuit": "closed",
        "quota_state": "ok",
        "open_until": None,
    }
    assert body["retrieval"]["top_k"] == settings.top_k
    assert body["limits"]["max_iterations"] == settings.agent_max_iterations


async def test_settings_ai_shows_an_open_circuit(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    await _trip_fake(db)
    await signed_in(client, org_a)
    p = (await client.get(f"{API}/settings/ai")).json()["providers"][0]
    assert (p["circuit"], p["healthy"], p["quota_state"]) == ("open", False, "rate_limited")
    assert p["open_until"] is not None


async def test_settings_ai_admin_only(client: AsyncClient, db: AsyncSession) -> None:
    employee = await make_member(db, "Org E", "employee@e.test", role="EMPLOYEE")
    await signed_in(client, employee)
    assert (await client.get(f"{API}/settings/ai")).status_code == 403


async def test_quota_reports_runs_used(client: AsyncClient, db: AsyncSession, org_a: User) -> None:
    await signed_in(client, org_a)
    for _ in range(2):
        await hit(db, f"user:{org_a.id}:runs:day", timedelta(days=1), 100)
    r = await client.get(f"{API}/quota")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "runs_used": 2,
        "runs_limit": 50,
        "live": True,
        "replay_available": False,
    }


async def test_quota_exceeded_sets_replay_available(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    await signed_in(client, org_a)
    conv = await new_conversation(client)
    db.add(
        AgentRun(
            organization_id=org_a.organization_id,
            conversation_id=uuid.UUID(conv),
            user_id=org_a.id,
            run_number=99,
            status="COMPLETED",
            input="recorded",
            thread_id="t-recorded",
            is_showcase=True,
        )
    )
    await db.commit()
    await _trip_fake(db)
    r = await ask(client, conv, "Check ORD-1042")
    assert r.status_code == 429
    assert r.json()["code"] == "quota_exceeded" and r.json()["replay_available"] is True
    q = (await client.get(f"{API}/quota")).json()
    assert (q["live"], q["replay_available"]) == (False, True)
