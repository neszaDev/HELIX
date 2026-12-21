import pytest
from httpx import AsyncClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.schema_check import check_embedding_dim

pytestmark = pytest.mark.anyio


async def test_embedding_dim_mismatch_refuses_start(db: AsyncSession) -> None:
    conn = await db.connection()
    await check_embedding_dim(conn, 384)
    with pytest.raises(RuntimeError, match="768"):
        await check_embedding_dim(conn, 768)


async def test_ready_reports_migrations_head(client: AsyncClient) -> None:
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": "ok", "migrations": "head"}


async def test_db_reconnect_after_server_close(client: AsyncClient, migrated_test_db: str) -> None:
    assert (await client.get("/api/v1/health/ready")).status_code == 200
    killer = create_engine(migrated_test_db, isolation_level="AUTOCOMMIT")
    with killer.connect() as conn:
        killed = conn.execute(
            text(
                "select count(pg_terminate_backend(pid)) from pg_stat_activity "
                "where datname = current_database() and pid <> pg_backend_pid()"
            )
        ).scalar_one()
    killer.dispose()
    assert killed >= 1
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 200
