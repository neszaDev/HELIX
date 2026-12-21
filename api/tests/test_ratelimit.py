from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ratelimit import hit

pytestmark = pytest.mark.anyio
WINDOW = timedelta(minutes=15)
T0 = datetime(2026, 12, 21, 10, 3, tzinfo=UTC)


async def test_hit_allows_limit_then_429_with_retry_after(db: AsyncSession) -> None:
    for _ in range(5):
        await hit(db, "login:a@x.test", WINDOW, 5, now=T0)
    with pytest.raises(HTTPException) as exc:
        await hit(db, "login:a@x.test", WINDOW, 5, now=T0)
    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": str(12 * 60)}


async def test_hit_counts_are_per_scope(db: AsyncSession) -> None:
    for _ in range(5):
        await hit(db, "login:a@x.test", WINDOW, 5, now=T0)
    await hit(db, "login:b@x.test", WINDOW, 5, now=T0)


async def test_hit_window_resets(db: AsyncSession) -> None:
    for _ in range(5):
        await hit(db, "login:a@x.test", WINDOW, 5, now=T0)
    await hit(db, "login:a@x.test", WINDOW, 5, now=T0 + WINDOW)
