"""Add refresh_tokens.rotated_at to tell refresh rotation apart from logout.

Revision ID: a4d2e8c6f913
Revises: c3b9e5a1f204
Create Date: 2026-12-19 23:00:00
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "a4d2e8c6f913"
down_revision = "c3b9e5a1f204"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "refresh_tokens", sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("refresh_tokens", "rotated_at")
