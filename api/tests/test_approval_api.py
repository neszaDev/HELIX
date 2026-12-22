import asyncio
import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.business_data import seed_business_data
from app.modules.auth.models import User
from app.modules.tools.models import SupportTicket
from tests.conftest import signed_in
from tests.test_chat_api import API, ask, colleague, new_conversation, parse_sse

pytestmark = pytest.mark.anyio
QUESTION = "Raise a ticket: ORD-1042 arrived with damaged tiles"


async def proposal(client: AsyncClient, db: AsyncSession, user: User) -> dict[str, Any]:
    """Sign `user` in, ask for a ticket and return the approval_required data plus run_id."""
    await seed_business_data(db, user.organization_id)
    client.cookies.clear()
    await signed_in(client, user)
    events = parse_sse((await ask(client, await new_conversation(client), QUESTION)).text)
    assert events[-1][2]["status"] == "AWAITING_APPROVAL", events
    gate = next(data for _, name, data in events if name == "approval_required")
    return {**gate, "run_id": events[0][2]["run_id"]}


async def decide(client: AsyncClient, gate: dict[str, Any], decision: str) -> Any:
    return await client.post(
        f"{API}/agent/runs/{gate['run_id']}/{decision}",
        json={"tool_call_id": gate["tool_call_id"], "note": "checked"},
    )


async def ticket_count(db: AsyncSession) -> int:
    return int(await db.scalar(select(func.count(SupportTicket.id))) or 0)


async def test_approve_over_api_creates_ticket(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    gate = await proposal(client, db, org_a)
    r = await decide(client, gate, "approve")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    assert events[0][1] == "run" and events[-1][2]["status"] == "COMPLETED"
    tickets = (await client.get(f"{API}/tickets")).json()["items"]
    assert [(t["code"], t["category"], t["order_number"]) for t in tickets] == [
        ("TCK-0001", "DAMAGED", "ORD-1042")
    ]
    assert tickets[0]["agent_run_id"] == gate["run_id"]
    detail = (await client.get(f"{API}/agent/runs/{gate['run_id']}")).json()
    [call] = detail["tool_calls"]
    assert call["status"] == "SUCCEEDED" and call["decided_by"] == str(org_a.id)
    assert call["decision_note"] == "checked" and detail["status"] == "COMPLETED"
    one = await client.get(f"{API}/tickets/{tickets[0]['id']}")
    assert one.status_code == 200 and one.json()["description"] == QUESTION


async def test_repeat_approve_409_same_ticket(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    gate = await proposal(client, db, org_a)
    assert (await decide(client, gate, "approve")).status_code == 200
    again = await decide(client, gate, "approve")
    assert again.status_code == 409 and again.json()["code"] == "already_decided"
    assert again.json()["ticket"]["code"] == "TCK-0001"
    assert await ticket_count(db) == 1


async def test_concurrent_approve_creates_one_ticket(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    gate = await proposal(client, db, org_a)
    first, second = await asyncio.gather(
        decide(client, gate, "approve"), decide(client, gate, "approve")
    )
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    assert await ticket_count(db) == 1


async def test_reject_over_api(client: AsyncClient, db: AsyncSession, org_a: User) -> None:
    gate = await proposal(client, db, org_a)
    r = await decide(client, gate, "reject")
    assert parse_sse(r.text)[-1][2]["status"] == "REJECTED"
    assert (await client.get(f"{API}/tickets")).json()["items"] == []
    assert (await decide(client, gate, "approve")).json()["ticket"] is None


async def test_other_employee_cannot_approve_404(
    client: AsyncClient, db: AsyncSession, org_a: User, org_b: User
) -> None:
    alice = await colleague(db, org_a, "alice@a.test")
    bob = await colleague(db, org_a, "bob@a.test")
    gate = await proposal(client, db, alice)
    for outsider in (bob, org_b):
        client.cookies.clear()
        await signed_in(client, outsider)
        assert (await decide(client, gate, "approve")).status_code == 404
    assert await ticket_count(db) == 0


async def test_admin_can_approve_org_run(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    alice = await colleague(db, org_a, "alice@a.test")
    gate = await proposal(client, db, alice)
    client.cookies.clear()
    await signed_in(client, org_a)
    assert (await decide(client, gate, "approve")).status_code == 200
    ticket = await db.scalar(select(SupportTicket))
    assert ticket is not None and (ticket.created_by, ticket.approved_by) == (alice.id, org_a.id)


async def test_cancel_only_when_awaiting(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    gate = await proposal(client, db, org_a)
    cancel = f"{API}/agent/runs/{gate['run_id']}/cancel"
    r = await client.post(cancel)
    assert r.status_code == 200 and r.json() == {"id": gate["run_id"], "status": "CANCELLED"}
    again = await client.post(cancel)
    assert again.status_code == 409 and again.json()["code"] == "not_awaiting_approval"
    assert (await decide(client, gate, "approve")).status_code == 409
    assert await ticket_count(db) == 0


async def test_approvals_lists_pending_only_for_visible_runs(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    alice = await colleague(db, org_a, "alice@a.test")
    bob = await colleague(db, org_a, "bob@a.test")
    gate = await proposal(client, db, alice)
    [item] = (await client.get(f"{API}/approvals")).json()["items"]
    assert item["tool_call_id"] == gate["tool_call_id"] and item["run_code"] == "RUN-0001"
    assert item["tool"] == "create_support_ticket"
    client.cookies.clear()
    await signed_in(client, bob)
    assert (await client.get(f"{API}/approvals")).json()["items"] == []
    client.cookies.clear()
    await signed_in(client, alice)
    await decide(client, gate, "reject")
    assert (await client.get(f"{API}/approvals")).json()["items"] == []


async def test_ticket_foreign_org_404(
    client: AsyncClient, db: AsyncSession, org_a: User, org_b: User
) -> None:
    gate = await proposal(client, db, org_a)
    await decide(client, gate, "approve")
    [ticket] = (await client.get(f"{API}/tickets")).json()["items"]
    client.cookies.clear()
    await signed_in(client, org_b)
    assert (await client.get(f"{API}/tickets/{ticket['id']}")).status_code == 404
    assert (await client.get(f"{API}/tickets")).json()["items"] == []


async def test_approve_unknown_tool_call_404(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    gate = await proposal(client, db, org_a)
    r = await decide(client, {**gate, "tool_call_id": str(uuid.uuid4())}, "approve")
    assert r.status_code == 404
    bad = await client.post(
        f"{API}/agent/runs/{gate['run_id']}/approve",
        json={"tool_call_id": gate["tool_call_id"], "org_id": str(uuid.uuid4())},
    )
    assert bad.status_code == 422
