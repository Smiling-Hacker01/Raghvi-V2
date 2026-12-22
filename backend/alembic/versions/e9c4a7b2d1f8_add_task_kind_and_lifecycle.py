"""Tasks get a kind (task / habit / goal), a failed state, and daily habit check-ins.

Existing tasks become goals: they keep their dates and are never failed for a day
that passed before this change.

Revision ID: e9c4a7b2d1f8
Revises: d5f1b8a3c7e2
Create Date: 2026-12-22 22:00:00
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "e9c4a7b2d1f8"
down_revision = "d5f1b8a3c7e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Rows that exist now are filled in as goals; new rows default to one-off tasks.
    op.add_column(
        "tasks", sa.Column("kind", sa.String(20), server_default="goal", nullable=False)
    )
    op.alter_column("tasks", "kind", server_default="task")
    op.add_column("tasks", sa.Column("failed_at", sa.DateTime(), nullable=True))
    op.add_column("tasks", sa.Column("remind_time", sa.String(5), nullable=True))
    op.add_column("tasks", sa.Column("followed_up_at", sa.DateTime(), nullable=True))
    op.add_column(
        "tasks",
        sa.Column("reschedule_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_table(
        "habit_checkins",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("done", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("task_id", "day", name="uq_habit_checkin_day"),
    )
    op.create_index("ix_habit_checkins_task_id", "habit_checkins", ["task_id"])
    op.create_index("ix_habit_checkins_user_id", "habit_checkins", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_habit_checkins_user_id", table_name="habit_checkins")
    op.drop_index("ix_habit_checkins_task_id", table_name="habit_checkins")
    op.drop_table("habit_checkins")
    op.drop_column("tasks", "reschedule_count")
    op.drop_column("tasks", "followed_up_at")
    op.drop_column("tasks", "remind_time")
    op.drop_column("tasks", "failed_at")
    op.drop_column("tasks", "kind")
