"""per-org document counter so DOC-nn codes are never reused after deletes

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("last_doc_number", sa.Integer(), server_default="0", nullable=False),
    )
    op.execute(
        "UPDATE organizations o SET last_doc_number = d.n FROM ("
        " SELECT organization_id, max(doc_number) AS n FROM documents GROUP BY organization_id"
        ") d WHERE o.id = d.organization_id"
    )


def downgrade() -> None:
    op.drop_column("organizations", "last_doc_number")
