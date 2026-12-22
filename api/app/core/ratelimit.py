import math
from datetime import UTC, datetime, timedelta

from sqlalchemy import DateTime, Integer, String, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.errors import ApiError
from app.infrastructure.db import Base


class UsageCounter(Base):
    """Fixed-window counters for rate limits and quotas (shared across serverless instances)."""

    __tablename__ = "usage_counters"
    scope: Mapped[str] = mapped_column(String(80), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, server_default="0")


def _window_start(now: datetime, window: timedelta) -> datetime:
    step = window.total_seconds()
    return datetime.fromtimestamp(now.timestamp() // step * step, UTC)


async def peek(db: AsyncSession, scope: str, window: timedelta) -> int:
    """The current window's count, without counting an attempt."""
    start = _window_start(datetime.now(UTC), window)
    count = await db.scalar(
        select(UsageCounter.count).where(
            UsageCounter.scope == scope, UsageCounter.window_start == start
        )
    )
    return count or 0


async def hit(
    db: AsyncSession,
    scope: str,
    window: timedelta,
    limit: int,
    *,
    now: datetime | None = None,
) -> None:
    """Count one attempt in the fixed window; raise 429 once the limit is exceeded.

    Commits on its own so an attempt still counts when the caller's work fails.
    """
    now = now or datetime.now(UTC)
    start = _window_start(now, window)
    stmt = (
        insert(UsageCounter)
        .values(scope=scope, window_start=start, count=1)
        .on_conflict_do_update(
            index_elements=["scope", "window_start"],
            set_={"count": UsageCounter.count + 1},
        )
        .returning(UsageCounter.count)
    )
    count = (await db.execute(stmt)).scalar_one()
    await db.commit()
    if count > limit:
        retry = max(1, math.ceil((start + window - now).total_seconds()))
        raise ApiError(
            429, "rate_limited", "Too many attempts. Try again later.", {"Retry-After": str(retry)}
        )
