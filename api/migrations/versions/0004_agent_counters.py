"""per-org run counter (RUN-nnnn) and the LLM circuit-breaker table

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("last_run_number", sa.Integer(), server_default="0", nullable=False),
    )
    op.execute(
        "UPDATE organizations o SET last_run_number = r.n FROM ("
        " SELECT organization_id, max(run_number) AS n FROM agent_runs GROUP BY organization_id"
        ") r WHERE o.id = r.organization_id"
    )
    op.create_table(
        "llm_breakers",
        sa.Column("provider", sa.String(50), primary_key=True),
        sa.Column("model", sa.String(100), primary_key=True),
        sa.Column("open_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(50), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("llm_breakers")
    op.drop_column("organizations", "last_run_number")
