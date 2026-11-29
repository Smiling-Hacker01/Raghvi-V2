"""Add pgvector embedding column + ANN index to memories.

Revision ID: f3a9c1b7d2e4
Revises: e7f1a2b3c4d5
Create Date: 2026-11-29 10:00:00
"""

from alembic import op
from pgvector.sqlalchemy import Vector
import sqlalchemy as sa

from app.models.memory import EMBEDDING_DIM

# revision identifiers, used by Alembic.
revision = "f3a9c1b7d2e4"
down_revision = "e7f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column("memories", sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=True))
    op.execute(
        "CREATE INDEX ix_memory_embedding ON memories "
        "USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.drop_index("ix_memory_embedding", table_name="memories")
    op.drop_column("memories", "embedding")
