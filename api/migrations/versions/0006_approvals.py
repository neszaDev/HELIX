"""approvals: per-org ticket counter (TCK-nnnn), agent_runs.resumed_at, LangGraph checkpoint tables

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import psycopg
import sqlalchemy as sa
from alembic import op
from langgraph.checkpoint.postgres import PostgresSaver

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECKPOINT_TABLES = (
    "checkpoint_writes",
    "checkpoint_blobs",
    "checkpoints",
    "checkpoint_migrations",
)


def _dsn() -> str:
    url = op.get_bind().engine.url.set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("last_ticket_number", sa.Integer(), server_default="0", nullable=False),
    )
    op.execute(
        "UPDATE organizations o SET last_ticket_number = t.n FROM ("
        " SELECT organization_id, max(ticket_number) AS n FROM support_tickets"
        " GROUP BY organization_id) t WHERE o.id = t.organization_id"
    )
    op.add_column("agent_runs", sa.Column("resumed_at", sa.DateTime(timezone=True)))
    # The saver's own DDL (some of it CONCURRENTLY) needs an autocommit connection of its own.
    with psycopg.connect(_dsn(), autocommit=True) as conn:
        PostgresSaver(conn).setup()


def downgrade() -> None:
    for table in CHECKPOINT_TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.drop_column("agent_runs", "resumed_at")
    op.drop_column("organizations", "last_ticket_number")
