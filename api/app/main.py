from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import RequestContextMiddleware, configure_logging
from app.core.schema_check import check_embedding_dim
from app.infrastructure.db import make_engine, make_sessionmaker
from app.modules import health
from app.modules.agent.router import approvals_router
from app.modules.agent.router import router as agent_router
from app.modules.agent.service import reap_stale_runs
from app.modules.auth.me_router import router as me_router
from app.modules.auth.router import router as auth_router
from app.modules.conversations.router import router as conversations_router
from app.modules.conversations.service import shutdown_runs
from app.modules.documents.router import router as documents_router
from app.modules.evaluations.router import router as evaluations_router
from app.modules.metrics.router import router as metrics_router
from app.modules.settings.router import router as settings_router
from app.modules.showcase.router import router as showcase_router
from app.modules.tickets.router import router as tickets_router

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    engine = make_engine(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with engine.connect() as conn:
            await check_embedding_dim(conn, settings.embedding_dim)
        async with app.state.sessionmaker() as db:
            await reap_stale_runs(db, settings)
        yield
        await shutdown_runs(grace_s=10)
        await engine.dispose()

    app = FastAPI(
        title="HELIX AI API",
        version="0.1.0",
        lifespan=lifespan,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url="/api/docs" if settings.api_docs else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = make_sessionmaker(engine)
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(auth_router, prefix=API_PREFIX)
    app.include_router(me_router, prefix=API_PREFIX)
    app.include_router(documents_router, prefix=API_PREFIX)
    app.include_router(evaluations_router, prefix=API_PREFIX)
    app.include_router(conversations_router, prefix=API_PREFIX)
    app.include_router(agent_router, prefix=API_PREFIX)
    app.include_router(approvals_router, prefix=API_PREFIX)
    app.include_router(tickets_router, prefix=API_PREFIX)
    app.include_router(settings_router, prefix=API_PREFIX)
    app.include_router(metrics_router, prefix=API_PREFIX)
    app.include_router(showcase_router, prefix=API_PREFIX)
    return app


app = create_app()
