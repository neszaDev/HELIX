from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Depends
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.deps import AuthContext, require_admin
from app.main import create_app
from app.modules.auth.models import AuthSession, User
from tests.conftest import PASSWORD, make_member, signed_in

pytestmark = pytest.mark.anyio
API = "/api/v1/auth"
NEW = {
    "email": "owner@new.test",
    "password": "a long enough passphrase",
    "full_name": "Owner Person",
    "organization_name": "New Co",
}


def _app_client(settings: Settings) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app(settings)), base_url="http://test")


async def test_register_creates_org_admin(client: AsyncClient) -> None:
    r = await client.post(f"{API}/register", json=NEW)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["email"] == "owner@new.test"
    assert body["user"]["role"] == "ADMIN"
    assert body["organization"]["name"] == "New Co"
    assert "helix_session" in client.cookies and "helix_csrf" in client.cookies
    me = await client.get(f"{API}/me")
    assert me.json()["user"]["id"] == body["user"]["id"]


async def test_register_disabled_403(app_settings: Settings) -> None:
    async with _app_client(app_settings.model_copy(update={"registration_enabled": False})) as c:
        r = await c.post(f"{API}/register", json=NEW)
    assert r.status_code == 403
    assert r.json()["code"] == "registration_disabled"


async def test_register_weak_password_422(client: AsyncClient) -> None:
    for pw in ("short", "password1234"):
        r = await client.post(f"{API}/register", json={**NEW, "password": pw})
        assert r.status_code == 422
        assert r.json()["errors"][0]["loc"][-1] == "password"


async def test_register_duplicate_email_409(client: AsyncClient, org_a: User) -> None:
    r = await client.post(f"{API}/register", json={**NEW, "email": "ADMIN@a.test"})
    assert r.status_code == 409
    assert r.json()["code"] == "email_taken"


async def test_email_is_case_insensitive(client: AsyncClient, db: AsyncSession) -> None:
    r = await client.post(f"{API}/register", json={**NEW, "email": "  Owner@New.TEST "})
    assert r.status_code == 201
    assert r.json()["user"]["email"] == "owner@new.test"
    client.cookies.clear()
    r = await client.post(f"{API}/login", json={"email": "OWNER@new.test", "password": PASSWORD})
    assert r.status_code == 200
    assert (await db.scalar(select(func.count()).select_from(User))) == 1


async def test_login_wrong_password_generic_error(client: AsyncClient, org_a: User) -> None:
    wrong = await client.post(f"{API}/login", json={"email": org_a.email, "password": "nope" * 4})
    unknown = await client.post(f"{API}/login", json={"email": "who@x.test", "password": "x" * 12})
    assert wrong.status_code == unknown.status_code == 401
    strip = lambda b: {k: v for k, v in b.items() if k != "request_id"}  # noqa: E731
    assert strip(wrong.json()) == strip(unknown.json())
    assert wrong.json()["code"] == "invalid_credentials"
    assert "helix_session" not in client.cookies


async def test_login_rejects_non_json_body(client: AsyncClient, org_a: User) -> None:
    body = f'{{"email": "{org_a.email}", "password": "{PASSWORD}"}}'
    r = await client.post(f"{API}/login", content=body, headers={"Content-Type": "text/plain"})
    assert r.status_code in (415, 422), r.status_code
    assert "helix_session" not in client.cookies


async def test_session_cookie_flags(app_settings: Settings, db: AsyncSession) -> None:
    user = await make_member(db, "Org S", "s@s.test")
    for secure in (False, True):
        async with _app_client(app_settings.model_copy(update={"cookie_secure": secure})) as c:
            r = await c.post(f"{API}/login", json={"email": user.email, "password": PASSWORD})
        cookies = {h.split("=", 1)[0]: h.lower() for h in r.headers.get_list("set-cookie")}
        assert "httponly" in cookies["helix_session"]
        assert "httponly" not in cookies["helix_csrf"]
        for h in cookies.values():
            assert "samesite=lax" in h and "path=/" in h
            assert ("secure" in h.replace("samesite", "")) is secure


async def test_me_returns_user_and_org(client: AsyncClient, org_a: User) -> None:
    await signed_in(client, org_a)
    me = (await client.get(f"{API}/me")).json()
    assert me["user"] == {
        "id": str(org_a.id),
        "email": "admin@a.test",
        "full_name": "Org A Admin",
        "role": "ADMIN",
        "is_demo": False,
    }
    assert me["organization"] == {
        "id": str(org_a.organization_id),
        "name": "Org A",
        "is_demo": False,
    }


async def test_authenticated_json_is_not_stored_by_caches(client: AsyncClient, org_a: User) -> None:
    # brief §9 M1: a shared or browser cache must not keep a user's data
    await signed_in(client, org_a)
    assert (await client.get(f"{API}/me")).headers["cache-control"] == "no-store"
    assert (await client.get(f"{API}/nope")).headers["cache-control"] == "no-store"
    assert (await client.get("/api/v1/nope")).headers["cache-control"] == "no-store"


async def test_me_requires_session_401(client: AsyncClient) -> None:
    r = await client.get(f"{API}/me")
    assert r.status_code == 401
    assert r.json()["code"] == "not_authenticated"


async def test_me_with_unknown_token_401(client: AsyncClient) -> None:
    client.cookies.set("helix_session", "forged-or-deleted-token")
    r = await client.get(f"{API}/me")
    assert r.status_code == 401
    assert r.json()["code"] == "not_authenticated"
    cleared = [h for h in r.headers.get_list("set-cookie") if h.startswith("helix_session=")]
    assert cleared and "max-age=0" in cleared[0].lower()


async def test_csrf_required_on_post(client: AsyncClient, org_a: User) -> None:
    await signed_in(client, org_a)
    for header in (None, "wrong-token"):
        headers = {"X-CSRF-Token": header} if header else {}
        client.headers.pop("X-CSRF-Token", None)
        r = await client.post(f"{API}/logout", headers=headers)
        assert r.status_code == 403
        assert r.json()["code"] == "csrf_failed"
    assert (await client.get(f"{API}/me")).status_code == 200


async def test_logout_revokes_session(client: AsyncClient, org_a: User, db: AsyncSession) -> None:
    await signed_in(client, org_a)
    token = client.cookies["helix_session"]
    r = await client.post(f"{API}/logout")
    assert r.status_code == 204
    assert (await db.scalar(select(func.count()).select_from(AuthSession))) == 0
    client.cookies.set("helix_session", token)
    assert (await client.get(f"{API}/me")).status_code == 401


async def _age_session(db: AsyncSession, **values: datetime) -> None:
    await db.execute(update(AuthSession).values(**values))
    await db.commit()


async def test_session_idle_expiry(client: AsyncClient, org_a: User, db: AsyncSession) -> None:
    await signed_in(client, org_a)
    await _age_session(db, last_seen_at=datetime.now(UTC) - timedelta(hours=25))
    r = await client.get(f"{API}/me")
    assert r.status_code == 401
    assert r.json()["code"] == "session_expired"
    assert (await db.scalar(select(func.count()).select_from(AuthSession))) == 0


async def test_session_absolute_expiry(client: AsyncClient, org_a: User, db: AsyncSession) -> None:
    await signed_in(client, org_a)
    await _age_session(db, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    r = await client.get(f"{API}/me")
    assert r.status_code == 401
    assert r.json()["code"] == "session_expired"


async def test_session_slides_last_seen(client: AsyncClient, org_a: User, db: AsyncSession) -> None:
    await signed_in(client, org_a)
    old = datetime.now(UTC) - timedelta(hours=2)
    await _age_session(db, last_seen_at=old)
    assert (await client.get(f"{API}/me")).status_code == 200
    db.expire_all()
    seen = await db.scalar(select(AuthSession.last_seen_at))
    assert seen is not None and seen > old + timedelta(hours=1)


async def test_login_rate_limited_after_5(client: AsyncClient, org_a: User) -> None:
    bad = {"email": "Admin@A.test", "password": "wrong password here"}
    for _ in range(5):
        assert (await client.post(f"{API}/login", json=bad)).status_code == 401
    r = await client.post(f"{API}/login", json={"email": org_a.email, "password": PASSWORD})
    assert r.status_code == 429
    assert r.json()["code"] == "rate_limited"
    assert int(r.headers["Retry-After"]) > 0


async def test_require_admin_403_for_employee(app_settings: Settings, db: AsyncSession) -> None:
    app = create_app(app_settings)

    @app.get("/api/v1/admin-only")
    async def admin_only(ctx: AuthContext = Depends(require_admin)) -> dict[str, str]:  # noqa: B008
        return {"role": ctx.role}

    employee = await make_member(db, "Org E", "emp@e.test", role="EMPLOYEE")
    admin = await make_member(db, "Org F", "adm@f.test")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        await signed_in(c, employee)
        r = await c.get("/api/v1/admin-only")
        assert r.status_code == 403
        assert r.json()["code"] == "forbidden"
        c.cookies.clear()
        await signed_in(c, admin)
        assert (await c.get("/api/v1/admin-only")).json() == {"role": "ADMIN"}


async def test_orgs_isolated_me(client: AsyncClient, org_a: User, org_b: User) -> None:
    await signed_in(client, org_a)
    assert (await client.get(f"{API}/me")).json()["organization"]["name"] == "Org A"
    client.cookies.clear()
    await signed_in(client, org_b)
    assert (await client.get(f"{API}/me")).json()["organization"]["name"] == "Org B"


async def test_new_session_purges_expired_rows(
    client: AsyncClient, org_a: User, db: AsyncSession
) -> None:
    await signed_in(client, org_a)
    await _age_session(db, last_seen_at=datetime.now(UTC) - timedelta(hours=25))
    client.cookies.clear()
    await signed_in(client, org_a)
    assert (await db.scalar(select(func.count()).select_from(AuthSession))) == 1


async def test_login_replaces_incoming_session(
    client: AsyncClient, org_a: User, db: AsyncSession
) -> None:
    await signed_in(client, org_a)
    await signed_in(client, org_a)
    assert (await db.scalar(select(func.count()).select_from(AuthSession))) == 1
