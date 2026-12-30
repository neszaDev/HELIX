from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.agent.models import AgentRun
from app.modules.auth.models import User
from app.modules.conversations.models import Conversation
from tests.conftest import make_member, signed_in

pytestmark = pytest.mark.anyio
OVERVIEW = "/api/v1/metrics/overview"


async def add_runs(db: AsyncSession, user: User, *specs: tuple[str, int, timedelta]) -> None:
    """One conversation, then a run per (status, latency_ms, age) with 100 in / 10 out tokens."""
    conv = Conversation(organization_id=user.organization_id, user_id=user.id, title="t")
    db.add(conv)
    await db.flush()
    now = datetime.now(UTC)
    for n, (status, latency, age) in enumerate(specs, start=1):
        db.add(
            AgentRun(
                organization_id=user.organization_id,
                conversation_id=conv.id,
                user_id=user.id,
                run_number=n + 1000 * len(user.email),
                status=status,
                input="q",
                thread_id=f"t-{user.email}-{n}",
                latency_ms=latency,
                input_tokens=100,
                output_tokens=10,
                started_at=now - age,
            )
        )
    await db.commit()


async def test_overview_scoped_to_org(
    client: AsyncClient, db: AsyncSession, org_a: User, org_b: User
) -> None:
    hour = timedelta(hours=1)
    await add_runs(
        db, org_a, ("COMPLETED", 1000, hour), ("COMPLETED", 3000, hour), ("FAILED", 500, hour)
    )
    await add_runs(db, org_b, ("COMPLETED", 9000, hour), ("AWAITING_APPROVAL", 100, hour))
    await signed_in(client, org_a)
    r = await client.get(OVERVIEW)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["range"] == "7d"
    assert (body["runs"], body["errors"], body["pending_approvals"]) == (3, 1, 0)
    assert body["success_rate"] == pytest.approx(2 / 3, abs=1e-4)
    assert (body["tokens_in"], body["tokens_out"]) == (300, 30)
    assert body["p50_latency_ms"] == 1000
    assert len(body["series"]) == 7
    assert sum(b["completed"] for b in body["series"]) == 2
    assert len(body["recent_runs"]) == 3
    assert all(
        {"id", "run_code", "status", "input", "started_at"} <= run.keys()
        for run in body["recent_runs"]
    )


async def test_overview_employee_sees_own_runs(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    employee = await make_member(db, "Org E", "e@e.test", role="EMPLOYEE")
    employee.organization_id = org_a.organization_id
    await db.commit()
    hour = timedelta(hours=1)
    await add_runs(db, org_a, ("COMPLETED", 1000, hour), ("COMPLETED", 1000, hour))
    await add_runs(db, employee, ("COMPLETED", 2000, hour))
    await signed_in(client, employee)
    body = (await client.get(OVERVIEW)).json()
    assert body["runs"] == 1 and body["latest_eval"] is None


async def test_overview_series_fills_empty_buckets(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    await add_runs(
        db, org_a, ("FAILED", 100, timedelta(hours=3)), ("COMPLETED", 100, timedelta(days=3))
    )
    await signed_in(client, org_a)
    body = (await client.get(OVERVIEW, params={"range": "24h"})).json()
    series = body["series"]
    assert len(series) == 24 and body["runs"] == 1
    assert sum(b["runs"] for b in series) == 1
    hit = [b for b in series if b["runs"]]
    assert hit[0]["errors"] == 1 and hit[0]["completed"] == 0 and hit[0]["tokens"] == 110
    assert series == sorted(series, key=lambda b: b["bucket"])


async def test_overview_empty_org_has_null_rates(client: AsyncClient, org_a: User) -> None:
    await signed_in(client, org_a)
    body = (await client.get(OVERVIEW, params={"range": "30d"})).json()
    assert body["runs"] == 0 and body["success_rate"] is None and body["p95_latency_ms"] is None
    assert len(body["series"]) == 30


async def test_overview_rejects_unknown_range(client: AsyncClient, org_a: User) -> None:
    await signed_in(client, org_a)
    assert (await client.get(OVERVIEW, params={"range": "1y"})).status_code == 422
