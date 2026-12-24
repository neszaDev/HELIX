"""Circuit breaker per (provider, model), in Postgres so every instance sees it."""

import math
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, String, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db import Base

if TYPE_CHECKING:
    from app.infrastructure.llm.factory import ModelSlot


class LlmBreaker(Base):
    __tablename__ = "llm_breakers"
    provider: Mapped[str] = mapped_column(String(50), primary_key=True)
    model: Mapped[str] = mapped_column(String(100), primary_key=True)
    open_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(String(50))


MAX_RETRY_AFTER_S = 7 * 86400  # longer is not a real wait: treat it like a missing header


def open_until(retry_after: str | None, now: datetime | None = None) -> datetime:
    """Retry-After (seconds, fractional too, or an HTTP date) when usable, else the next UTC
    midnight (daily free quotas reset)."""
    now = now or datetime.now(UTC)
    value = (retry_after or "").strip()
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
            # a zone-less date (-0000) is UTC; a past one (clock skew) means retry now
            when = when if when.tzinfo else when.replace(tzinfo=UTC)
            seconds = max(0.0, (when - now).total_seconds())
        except (TypeError, ValueError, OverflowError):
            seconds = -1.0
    if 0 <= seconds <= MAX_RETRY_AFTER_S:  # also rejects nan, inf and absurd values
        return now + timedelta(seconds=math.ceil(seconds))
    tomorrow = (now + timedelta(days=1)).date()
    return datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=UTC)


async def closed_slots(db: AsyncSession, slots: "list[ModelSlot]") -> "list[ModelSlot]":
    rows = await db.execute(
        select(LlmBreaker.provider, LlmBreaker.model).where(
            LlmBreaker.open_until > datetime.now(UTC)
        )
    )
    tripped = {(p, m) for p, m in rows}
    return [s for s in slots if (s.provider, s.model) not in tripped]


async def trip(db: AsyncSession, slot: "ModelSlot", until: datetime, reason: str) -> None:
    stmt = insert(LlmBreaker).values(
        provider=slot.provider, model=slot.model, open_until=until, reason=reason
    )
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=["provider", "model"],
            set_={"open_until": stmt.excluded.open_until, "reason": stmt.excluded.reason},
        )
    )
    await db.commit()
