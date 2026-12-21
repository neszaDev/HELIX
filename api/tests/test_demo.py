import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.seed import DEMO_ADMIN_EMAIL, DEMO_AGENT_EMAIL, seed_demo
from app.core.config import Settings
from app.core.security import hash_password
from app.main import create_app
from app.modules.auth.models import Organization, User

pytestmark = pytest.mark.anyio
API = "/api/v1/auth"


async def test_seed_is_idempotent(db: AsyncSession) -> None:
    first = await seed_demo(db)
    second = await seed_demo(db)
    assert first.org.id == second.org.id
    assert first.org.name == "Bricklore Supply Co. (demo)" and first.org.is_demo
    assert (await db.scalar(select(func.count()).select_from(Organization))) == 1
    users = (await db.scalars(select(User).order_by(User.role))).all()
    assert [(u.email, u.role, u.is_demo) for u in users] == [
        (DEMO_ADMIN_EMAIL, "ADMIN", True),
        (DEMO_AGENT_EMAIL, "EMPLOYEE", True),
    ]


@pytest.mark.parametrize("role", ["EMPLOYEE", "ADMIN"])
async def test_demo_login_signs_into_demo_org(client: AsyncClient, role: str) -> None:
    r = await client.post(f"{API}/demo", json={"role": role})
    assert r.status_code == 200, r.text
    me = (await client.get(f"{API}/me")).json()
    assert me["user"]["role"] == role and me["user"]["is_demo"] is True
    assert me["organization"]["name"] == "Bricklore Supply Co. (demo)"


async def test_demo_login_rejects_unknown_role(client: AsyncClient) -> None:
    r = await client.post(f"{API}/demo", json={"role": "OWNER"})
    assert r.status_code == 422


async def test_demo_login_disabled_when_flag_off(app_settings: Settings) -> None:
    app = create_app(app_settings.model_copy(update={"demo_mode": False}))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post(f"{API}/demo", json={"role": "EMPLOYEE"})
    assert r.status_code == 404


async def test_demo_user_cannot_password_login(client: AsyncClient, db: AsyncSession) -> None:
    await seed_demo(db)
    # Even if a demo user's hash were known, password sign-in stays closed.
    await db.execute(
        update(User)
        .where(User.email == DEMO_ADMIN_EMAIL)
        .values(password_hash=hash_password("known passphrase"))
    )
    await db.commit()
    r = await client.post(
        f"{API}/login", json={"email": DEMO_ADMIN_EMAIL, "password": "known passphrase"}
    )
    assert r.status_code == 401
    assert r.json()["code"] == "invalid_credentials"


async def test_register_rejects_demo_domain(client: AsyncClient) -> None:
    body = {
        "password": "a long enough passphrase",
        "full_name": "Evil",
        "organization_name": "Evil",
    }
    for email in (DEMO_AGENT_EMAIL, "Demo-Admin@Bricklore.Example", "other@bricklore.example"):
        r = await client.post(f"{API}/register", json={**body, "email": email})
        assert r.status_code == 409, email
        assert r.json()["code"] == "email_taken"
    r = await client.post(f"{API}/demo", json={"role": "EMPLOYEE"})
    assert r.json()["organization"]["name"] == "Bricklore Supply Co. (demo)"


async def test_seed_completes_partial_demo_org(client: AsyncClient, db: AsyncSession) -> None:
    demo = await seed_demo(db)
    await db.delete(demo.admin)
    await db.commit()
    r = await client.post(f"{API}/demo", json={"role": "ADMIN"})
    assert r.status_code == 200
    assert r.json()["organization"]["id"] == str(demo.org.id)


async def test_demo_login_rate_limited(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.modules.auth.router.DEMO_LIMIT", 2)
    for _ in range(2):
        assert (await client.post(f"{API}/demo", json={"role": "EMPLOYEE"})).status_code == 200
    r = await client.post(f"{API}/demo", json={"role": "EMPLOYEE"})
    assert r.status_code == 429
