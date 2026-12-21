"""per-org document number for stable DOC-nn codes

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("doc_number", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE documents d SET doc_number = n.rn FROM ("
        " SELECT id, row_number() OVER (PARTITION BY organization_id ORDER BY created_at, id) AS rn"
        " FROM documents) n WHERE d.id = n.id"
    )
    op.alter_column("documents", "doc_number", nullable=False)
    op.create_unique_constraint(
        op.f("uq_documents_organization_id_doc_number"),
        "documents",
        ["organization_id", "doc_number"],
    )


def downgrade() -> None:
    op.drop_constraint(op.f("uq_documents_organization_id_doc_number"), "documents", type_="unique")
    op.drop_column("documents", "doc_number")
