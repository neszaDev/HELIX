import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app
from app.modules.auth.models import User
from tests.conftest import PASSWORD, signed_in

pytestmark = pytest.mark.anyio
NEW = "a-brand-new-passphrase"


async def test_patch_me_updates_full_name(client: AsyncClient, org_a: User) -> None:
    await signed_in(client, org_a)
    r = await client.patch("/api/v1/me", json={"full_name": "  Ana Lima "})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["full_name"] == "Ana Lima"


async def test_patch_me_rejects_unknown_keys(client: AsyncClient, org_a: User) -> None:
    await signed_in(client, org_a)
    r = await client.patch("/api/v1/me", json={"full_name": "Ana", "role": "ADMIN"})
    assert r.status_code == 422


async def test_demo_user_cannot_change_profile_403(client: AsyncClient) -> None:
    r = await client.post("/api/v1/auth/demo", json={"role": "EMPLOYEE"})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = client.cookies["helix_csrf"]
    r1 = await client.patch("/api/v1/me", json={"full_name": "Someone"})
    r2 = await client.post(
        "/api/v1/me/password", json={"current_password": "x" * 12, "new_password": NEW}
    )
    assert (r1.status_code, r1.json()["code"]) == (403, "demo_restricted")
    assert (r2.status_code, r2.json()["code"]) == (403, "demo_restricted")


async def test_password_change_revokes_other_sessions(
    client: AsyncClient, org_a: User, app_settings: Settings
) -> None:
    await signed_in(client, org_a)
    async with AsyncClient(
        transport=ASGITransport(app=create_app(app_settings)), base_url="http://test"
    ) as other:
        await signed_in(other, org_a)
        r = await client.post(
            "/api/v1/me/password", json={"current_password": PASSWORD, "new_password": NEW}
        )
        assert r.status_code == 204, r.text
        assert (await client.get("/api/v1/auth/me")).status_code == 200
        assert (await other.get("/api/v1/auth/me")).status_code == 401
    del client.headers["X-CSRF-Token"]
    client.cookies.clear()
    login = await client.post("/api/v1/auth/login", json={"email": org_a.email, "password": NEW})
    assert login.status_code == 200


async def test_password_change_wrong_current_400(client: AsyncClient, org_a: User) -> None:
    await signed_in(client, org_a)
    r = await client.post(
        "/api/v1/me/password", json={"current_password": "not-the-password", "new_password": NEW}
    )
    assert (r.status_code, r.json()["code"]) == (400, "invalid_password")
    client.cookies.clear()
    old = await client.post("/api/v1/auth/login", json={"email": org_a.email, "password": PASSWORD})
    assert old.status_code == 200


async def test_password_change_rejects_short_new_password(client: AsyncClient, org_a: User) -> None:
    await signed_in(client, org_a)
    r = await client.post(
        "/api/v1/me/password", json={"current_password": PASSWORD, "new_password": "short"}
    )
    assert r.status_code == 422
