import logging
from functools import cache
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

router = APIRouter(prefix="/health", tags=["health"])
log = logging.getLogger("helix.health")


ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


@cache
def _head_revision() -> str | None:
    if not ALEMBIC_INI.exists():
        return None
    return ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()


@router.get("")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    try:
        async with request.app.state.engine.connect() as conn:
            current = (
                await conn.execute(
                    text(
                        "select version_num from alembic_version "
                        "where to_regclass('alembic_version') is not null"
                    )
                )
            ).scalar_one_or_none()
    except Exception as exc:
        log.warning("readiness db check failed: %s", type(exc).__name__)
        return JSONResponse({"status": "error", "db": "error"}, status_code=503)
    head = _head_revision()
    migrations = "unknown" if head is None else ("head" if current == head else "behind")
    return JSONResponse({"status": "ok", "db": "ok", "migrations": migrations})
