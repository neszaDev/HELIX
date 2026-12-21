from alembic import command
from sqlalchemy import create_engine, text

from tests.conftest import alembic_config, recreate_database

TABLES = {
    "organizations",
    "users",
    "sessions",
    "documents",
    "document_files",
    "document_chunks",
    "conversations",
    "messages",
    "agent_runs",
    "tool_calls",
    "llm_calls",
    "products",
    "orders",
    "order_lines",
    "support_tickets",
    "usage_counters",
    "evaluation_runs",
    "evaluation_results",
}


def _tables(url: str) -> set[str]:
    eng = create_engine(url)
    with eng.connect() as conn:
        rows = conn.execute(text("select tablename from pg_tables where schemaname='public'"))
        names = {r[0] for r in rows}
    eng.dispose()
    return names


def test_migrations_roundtrip() -> None:
    url = recreate_database("helix_migrate_test")
    cfg = alembic_config(url)
    command.upgrade(cfg, "head")
    assert TABLES <= _tables(url)
    command.downgrade(cfg, "base")
    assert _tables(url) <= {"alembic_version"}
    command.upgrade(cfg, "head")
    assert TABLES <= _tables(url)


def test_schema_has_vector_dim_from_settings(migrated_test_db: str) -> None:
    eng = create_engine(migrated_test_db)
    with eng.connect() as conn:
        dim = conn.execute(
            text(
                "select atttypmod from pg_attribute "
                "where attrelid = 'document_chunks'::regclass and attname = 'embedding'"
            )
        ).scalar_one()
    eng.dispose()
    assert dim == 384


def test_hnsw_and_partial_indexes_exist(migrated_test_db: str) -> None:
    eng = create_engine(migrated_test_db)
    with eng.connect() as conn:
        defs = dict(conn.execute(text("select indexname, indexdef from pg_indexes")).all())
    eng.dispose()
    assert "USING hnsw" in defs["ix_chunks_embedding_hnsw"]
    assert "vector_cosine_ops" in defs["ix_chunks_embedding_hnsw"]
    assert "WHERE (idempotency_key IS NOT NULL)" in defs["ux_ticket_idem"]
    assert "WHERE ((status)::text = 'AWAITING_APPROVAL'::text)" in defs["ix_agent_runs_awaiting"]
