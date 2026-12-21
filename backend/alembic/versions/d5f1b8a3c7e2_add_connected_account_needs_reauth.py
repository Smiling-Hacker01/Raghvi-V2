"""Add connected_accounts.needs_reauth for accounts the user must reconnect.

Revision ID: d5f1b8a3c7e2
Revises: b7e3c9d1a2f6
Create Date: 2026-12-21 10:30:00
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "d5f1b8a3c7e2"
down_revision = "b7e3c9d1a2f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "connected_accounts",
        sa.Column("needs_reauth", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("connected_accounts", "needs_reauth")
