import os
from collections.abc import AsyncIterator, Iterator, Mapping
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import hash_password
from app.infrastructure.db import make_engine, make_sessionmaker
from app.main import create_app
from app.modules.auth.models import Organization, User

DEV_HOSTS = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}


def pg_target(env: Mapping[str, str]) -> str:
    """The server the suite may drop databases on (N4). Explicit only, and never the
    developer's own Postgres on the default port; CI's throwaway service is the exception."""
    url = env.get("TEST_PG", "")
    if not url:
        raise pytest.UsageError(
            "set TEST_PG to an isolated Postgres, e.g. the helix-e2e project: "
            "TEST_PG=postgresql+psycopg://helix:helix@localhost:15432"
        )
    u = urlsplit(url)
    if u.hostname in DEV_HOSTS and (u.port or 5432) == 5432 and env.get("CI") != "true":
        raise pytest.UsageError(
            f"TEST_PG points at the developer database ({u.hostname}:5432); "
            "use the helix-e2e project on :15432"
        )
    return url


PG = pg_target(os.environ)
TEST_DB = "helix_test"
TEST_URL = f"{PG}/{TEST_DB}"
API_DIR = Path(__file__).resolve().parents[1]


def recreate_database(name: str) -> str:
    if not name.endswith("_test"):
        raise ValueError(f"refusing to drop {name!r}: only *_test databases are recreated")
    admin = create_engine(f"{PG}/helix", isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    return f"{PG}/{name}"


def alembic_config(url: str) -> Config:
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "migrations"))
    cfg.attributes["url"] = url
    return cfg


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session", autouse=True)
def migrated_test_db() -> Iterator[str]:
    url = recreate_database(TEST_DB)
    command.upgrade(alembic_config(url), "head")
    yield url


@pytest.fixture(autouse=True)
def clean_tables(migrated_test_db: str) -> Iterator[None]:
    yield
    eng = create_engine(migrated_test_db)
    with eng.begin() as conn:
        tables = conn.execute(
            text(
                "select string_agg(quote_ident(tablename), ',') from pg_tables "
                "where schemaname = 'public' and tablename <> 'alembic_version'"
            )
        ).scalar_one()
        if tables:
            conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    eng.dispose()


@pytest.fixture
def app_settings() -> Settings:
    return Settings(_env_file=None, database_url=TEST_URL)


@pytest.fixture
async def db(app_settings: Settings) -> AsyncIterator[AsyncSession]:
    engine = make_engine(app_settings)
    async with make_sessionmaker(engine)() as session:
        yield session
    await engine.dispose()


async def _client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def client(app_settings: Settings) -> AsyncIterator[AsyncClient]:
    async for c in _client(create_app(app_settings)):
        yield c


@pytest.fixture
async def client_bad_db() -> AsyncIterator[AsyncClient]:
    settings = Settings(
        _env_file=None, database_url="postgresql+psycopg://nobody:x@127.0.0.1:1/none"
    )
    async for c in _client(create_app(settings)):
        yield c


@pytest.fixture
async def client_with_docs(app_settings: Settings) -> AsyncIterator[AsyncClient]:
    async for c in _client(create_app(app_settings.model_copy(update={"api_docs": True}))):
        yield c


@pytest.fixture
async def app_with_boom(app_settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(app_settings)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret-internal")

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
async def boom_client_raising(app_settings: Settings) -> AsyncIterator[AsyncClient]:
    """Default transport (raise_app_exceptions=True): an escaping exception fails the request."""
    app = create_app(app_settings)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret-internal")

    @app.get("/limited")
    async def limited() -> None:
        raise HTTPException(429, headers={"Retry-After": "30"})

    async for c in _client(app):
        yield c


PASSWORD = "a long enough passphrase"


async def make_member(db: AsyncSession, org_name: str, email: str, role: str = "ADMIN") -> User:
    org = Organization(name=org_name)
    db.add(org)
    await db.flush()
    user = User(
        organization_id=org.id,
        email=email,
        full_name=f"{org_name} {role.title()}",
        password_hash=hash_password(PASSWORD),
        role=role,
    )
    db.add(user)
    await db.commit()
    return user


@pytest.fixture
async def org_a(db: AsyncSession) -> User:
    return await make_member(db, "Org A", "admin@a.test")


@pytest.fixture
async def org_b(db: AsyncSession) -> User:
    return await make_member(db, "Org B", "admin@b.test")


async def signed_in(client: AsyncClient, user: User) -> AsyncClient:
    """Log in through the API and attach the CSRF header for unsafe requests."""
    r = await client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = client.cookies["helix_csrf"]
    return client
