"""Add Google Play Billing fields to subscription plans.

Adds a Play product-id mapping and an INR reference price to subscription_plans so a
verified Play purchase can be mapped to a plan's entitlements.
"""

import sqlalchemy as sa

from alembic import op

revision = "c3b9e5a1f204"
down_revision = "b8f3c1a9e021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("subscription_plans", sa.Column("play_product_id", sa.String(100), nullable=True))
    op.add_column("subscription_plans", sa.Column("price_inr", sa.Float, nullable=True))


def downgrade() -> None:
    op.drop_column("subscription_plans", "price_inr")
    op.drop_column("subscription_plans", "play_product_id")
