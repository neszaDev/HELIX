from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core.config import Settings


def make_engine(settings: Settings) -> AsyncEngine:
    # pre_ping: Neon drops idle pooled connections; reconnect instead of failing the request.
    return create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args={"connect_timeout": 2},
    )
