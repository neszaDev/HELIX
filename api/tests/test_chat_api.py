import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.business_data import seed_business_data
from app.core.deps import AuthContext
from app.core.security import hash_password
from app.infrastructure.llm.breaker import LlmBreaker
from app.modules.agent.models import AgentRun
from app.modules.auth.models import User
from app.modules.conversations import service as conversations
from app.modules.conversations.models import Conversation, Message
from tests.conftest import PASSWORD, signed_in

pytestmark = pytest.mark.anyio
API = "/api/v1"


def parse_sse(body: str) -> list[tuple[int, str, dict[str, Any]]]:
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if not line.startswith(":")
        )
        if fields:
            events.append((int(fields["id"]), fields["event"], json.loads(fields["data"])))
    return events


async def colleague(db: AsyncSession, admin: User, email: str, role: str = "EMPLOYEE") -> User:
    user = User(
        organization_id=admin.organization_id,
        email=email,
        full_name=email,
        password_hash=hash_password(PASSWORD),
        role=role,
    )
    db.add(user)
    await db.commit()
    return user


async def new_conversation(client: AsyncClient) -> str:
    r = await client.post(f"{API}/conversations", json={"title": "Order help"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def ask(client: AsyncClient, conv: str, text: str) -> Any:
    return await client.post(f"{API}/conversations/{conv}/messages", json={"content": text})


async def test_sse_event_order(client: AsyncClient, db: AsyncSession, org_a: User) -> None:
    await seed_business_data(db, org_a.organization_id)
    await signed_in(client, org_a)
    conv = await new_conversation(client)
    r = await ask(client, conv, "Check ORD-1042")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache, no-transform"  # the route's own, not no-store
    # no-transform: proxies (Next.js compression) must not gzip-buffer the stream
    assert r.headers["cache-control"] == "no-cache, no-transform"
    assert r.headers["x-accel-buffering"] == "no"
    events = parse_sse(r.text)
    ids = [i for i, _, _ in events]
    assert ids == list(range(1, len(ids) + 1))
    names = [n for _, n, _ in events]
    assert names[:2] == ["run", "status"] and names[-2:] == ["usage", "done"]
    first_step = names.index("step")
    assert names[first_step + 1] == "step_result"
    assert "token" in names[first_step:]
    assert events[0][2]["code"] == "RUN-0001" and events[-1][2]["status"] == "COMPLETED"
    messages = (await client.get(f"{API}/conversations/{conv}/messages")).json()
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["agent_run_id"] == events[0][2]["run_id"] == messages[0]["agent_run_id"]


async def test_run_completes_after_client_disconnect(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    """RF1: the consumer reads one event and goes away; the run still finishes and persists."""
    await seed_business_data(db, org_a.organization_id)
    conv = Conversation(organization_id=org_a.organization_id, user_id=org_a.id)
    db.add(conv)
    await db.commit()
    auth = AuthContext(org_a.id, org_a.organization_id, "ADMIN", False, uuid.uuid4())
    app_state = client._transport.app.state  # type: ignore[attr-defined]
    task, queue = await conversations.post_message(
        db, app_state, auth, conv.id, "Check ORD-1042", "r1"
    )
    first = await queue.get()
    assert first is not None and first.name == "run"
    del queue  # the SSE response is gone
    await asyncio.wait_for(task, 30)
    run = await db.scalar(select(AgentRun).where(AgentRun.conversation_id == conv.id))
    assert run is not None
    await db.refresh(run)
    assert run.status == "COMPLETED"
    answer = await db.scalar(
        select(Message).where(Message.agent_run_id == run.id, Message.role == "assistant")
    )
    assert answer is not None and "ORD-1042" in answer.content


async def test_concurrent_runs_get_distinct_numbers(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    await signed_in(client, org_a)
    conv = await new_conversation(client)
    a, b = await asyncio.gather(
        ask(client, conv, "Check ORD-1011"), ask(client, conv, "Check ORD-1012")
    )
    assert a.status_code == b.status_code == 200
    codes = {parse_sse(a.text)[0][2]["code"], parse_sse(b.text)[0][2]["code"]}
    assert codes == {"RUN-0001", "RUN-0002"}


async def test_cross_org_run_404(
    client: AsyncClient, db: AsyncSession, org_a: User, org_b: User
) -> None:
    await signed_in(client, org_a)
    conv = await new_conversation(client)
    run_id = parse_sse((await ask(client, conv, "Check ORD-1042")).text)[0][2]["run_id"]
    client.cookies.clear()
    await signed_in(client, org_b)
    r = await client.get(f"{API}/agent/runs/{run_id}")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert (await client.get(f"{API}/agent/runs")).json()["items"] == []


async def test_employee_sees_only_own_runs_admin_sees_org(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    alice = await colleague(db, org_a, "alice@a.test")
    bob = await colleague(db, org_a, "bob@a.test")
    run_ids = {}
    for user in (alice, bob):
        client.cookies.clear()
        await signed_in(client, user)
        conv = await new_conversation(client)
        run_ids[user.email] = parse_sse((await ask(client, conv, "Check ORD-1042")).text)[0][2][
            "run_id"
        ]
    # bob is signed in
    listed = [r["id"] for r in (await client.get(f"{API}/agent/runs")).json()["items"]]
    assert listed == [run_ids["bob@a.test"]]
    assert (await client.get(f"{API}/agent/runs/{run_ids['alice@a.test']}")).status_code == 404
    client.cookies.clear()
    await signed_in(client, org_a)
    listed = {r["id"] for r in (await client.get(f"{API}/agent/runs")).json()["items"]}
    assert listed == set(run_ids.values())
    mine = (await client.get(f"{API}/agent/runs", params={"mine": "true"})).json()["items"]
    assert mine == []


async def test_run_detail_has_trace(client: AsyncClient, db: AsyncSession, org_a: User) -> None:
    await seed_business_data(db, org_a.organization_id)
    await signed_in(client, org_a)
    conv = await new_conversation(client)
    run_id = parse_sse((await ask(client, conv, "Check ORD-1042")).text)[0][2]["run_id"]
    item = (await client.get(f"{API}/agent/runs")).json()["items"][0]
    assert item["code"] == "RUN-0001" and item["tool_count"] == 1
    assert item["status"] == "COMPLETED" and item["requires_approval"] is False
    detail = (await client.get(f"{API}/agent/runs/{run_id}")).json()
    assert detail["reasoning_summary"] == "Looked up ORD-1042 → answered"
    call = detail["tool_calls"][0]
    assert call["tool_name"] == "get_order_status" and call["status"] == "SUCCEEDED"
    assert call["arguments"] == {"order_number": "ORD-1042"} and call["latency_ms"] >= 0
    assert [c["status"] for c in detail["llm_calls"]] == ["OK", "OK"]
    assert {"provider", "model", "input_tokens", "output_tokens", "latency_ms"} <= set(
        detail["llm_calls"][0]
    )
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]


async def test_message_too_long_422(client: AsyncClient, org_a: User) -> None:
    await signed_in(client, org_a)
    conv = await new_conversation(client)
    assert (await ask(client, conv, "x" * 4001)).status_code == 422
    assert (await ask(client, conv, "   ")).status_code == 422
    r = await client.post(
        f"{API}/conversations/{conv}/messages", json={"content": "hi", "org_id": "x"}
    )
    assert r.status_code == 422


async def test_chat_rate_limit_429(client: AsyncClient, org_a: User) -> None:
    await signed_in(client, org_a)
    conv = await new_conversation(client)
    for _ in range(6):
        assert (await ask(client, conv, "Check ORD-1042")).status_code == 200
    r = await ask(client, conv, "Check ORD-1042")
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
    assert "retry-after" in r.headers


async def test_quota_exceeded_when_all_breakers_open(
    client: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    db.add(
        LlmBreaker(
            provider="fake",
            model="fake",
            open_until=datetime.now(UTC) + timedelta(hours=1),
            reason="rate_limited",
        )
    )
    await db.commit()
    await signed_in(client, org_a)
    conv = await new_conversation(client)
    r = await ask(client, conv, "Check ORD-1042")
    assert r.status_code == 429
    assert r.json()["code"] == "quota_exceeded" and r.json()["replay_available"] is False
    assert (await client.get(f"{API}/conversations/{conv}/messages")).json() == []


async def test_conversation_cross_org_404_and_delete(
    client: AsyncClient, db: AsyncSession, org_a: User, org_b: User
) -> None:
    await signed_in(client, org_a)
    conv = await new_conversation(client)
    listed = (await client.get(f"{API}/conversations")).json()
    assert [c["id"] for c in listed["items"]] == [conv] and listed["next_cursor"] is None
    client.cookies.clear()
    await signed_in(client, org_b)
    for r in (
        await client.get(f"{API}/conversations/{conv}"),
        await client.get(f"{API}/conversations/{conv}/messages"),
        await ask(client, conv, "hello"),
        await client.delete(f"{API}/conversations/{conv}"),
    ):
        assert r.status_code == 404 and r.json()["code"] == "not_found"
    client.cookies.clear()
    await signed_in(client, org_a)
    assert (await client.delete(f"{API}/conversations/{conv}")).status_code == 204
    assert (await client.get(f"{API}/conversations/{conv}")).status_code == 404


async def test_shutdown_cancels_live_runs(
    client: AsyncClient, db: AsyncSession, org_a: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.infrastructure.llm.factory import ModelSlot
    from tests.test_agent import Hangs

    monkeypatch.setattr(conversations, "llm_slots", lambda _: [ModelSlot("fake", "fake", Hangs())])
    conv = Conversation(organization_id=org_a.organization_id, user_id=org_a.id)
    db.add(conv)
    await db.commit()
    auth = AuthContext(org_a.id, org_a.organization_id, "ADMIN", False, uuid.uuid4())
    app_state = client._transport.app.state  # type: ignore[attr-defined]
    task, _ = await conversations.post_message(db, app_state, auth, conv.id, "hi", "r1")
    await asyncio.sleep(0.5)
    await conversations.shutdown_runs(grace_s=0.1)
    assert task.done()
    run = await db.scalar(select(AgentRun).where(AgentRun.conversation_id == conv.id))
    assert run is not None
    await db.refresh(run)
    assert (run.status, run.error_code) == ("FAILED", "interrupted")


async def test_demo_visitors_cannot_see_each_others_chats(
    client: AsyncClient, db: AsyncSession
) -> None:
    from app.cli.seed import seed_demo

    await seed_demo(db)

    async def visitor() -> dict[str, str]:
        client.cookies.clear()
        r = await client.post(f"{API}/auth/demo", json={"role": "EMPLOYEE"})
        assert r.status_code == 200
        client.headers["X-CSRF-Token"] = client.cookies["helix_csrf"]
        return dict(client.cookies)

    first = await visitor()
    conv = await new_conversation(client)
    run_id = parse_sse((await ask(client, conv, "Check ORD-1042")).text)[0][2]["run_id"]
    for _ in range(5):  # the visitor spends the whole per-minute chat allowance
        assert (await ask(client, conv, "Check ORD-1042")).status_code == 200

    second = await visitor()
    assert second["helix_session"] != first["helix_session"]
    assert (await client.get(f"{API}/conversations")).json()["items"] == []
    assert (await client.get(f"{API}/conversations/{conv}")).status_code == 404
    assert (await client.get(f"{API}/conversations/{conv}/messages")).status_code == 404
    assert (await client.get(f"{API}/agent/runs")).json()["items"] == []
    assert (await client.get(f"{API}/agent/runs/{run_id}")).status_code == 404
    own = await new_conversation(client)  # and the first visitor's limit is not theirs
    assert (await ask(client, own, "Check ORD-1042")).status_code == 200
