from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def _client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async for c in _client(create_app()):
        yield c


@pytest.fixture
async def client_bad_db() -> AsyncIterator[AsyncClient]:
    settings = Settings(database_url="postgresql+psycopg://nobody:x@127.0.0.1:1/none")
    async for c in _client(create_app(settings)):
        yield c


@pytest.fixture
async def app_with_boom() -> AsyncIterator[AsyncClient]:
    app = create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret-internal")

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
async def client_with_docs() -> AsyncIterator[AsyncClient]:
    async for c in _client(create_app(Settings(api_docs=True))):
        yield c


@pytest.fixture
async def boom_client_raising() -> AsyncIterator[AsyncClient]:
    """Default transport (raise_app_exceptions=True): an escaping exception fails the request."""
    app = create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret-internal")

    @app.get("/limited")
    async def limited() -> None:
        raise HTTPException(429, headers={"Retry-After": "30"})

    async for c in _client(app):
        yield c
