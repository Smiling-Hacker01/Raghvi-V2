"""Drop the creator's family names and Instagram from creator_profile.

Raghvi must never share them, so they are not stored at all.

Revision ID: b7e3c9d1a2f6
Revises: a4d2e8c6f913
Create Date: 2026-12-20 22:30:00
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "b7e3c9d1a2f6"
down_revision = "a4d2e8c6f913"
branch_labels = None
depends_on = None

_PRIVATE = ("father_name", "mother_name", "girlfriend_name")


def upgrade() -> None:
    for column in _PRIVATE:
        op.drop_column("creator_profile", column)
    op.drop_column("creator_profile", "instagram_url")


def downgrade() -> None:
    # The values are not restored: they were removed on purpose.
    for column in _PRIVATE:
        op.add_column("creator_profile", sa.Column(column, sa.String(100), nullable=True))
    op.add_column("creator_profile", sa.Column("instagram_url", sa.String(500), nullable=True))
