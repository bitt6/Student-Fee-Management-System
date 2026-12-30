"""Create weekly class routine slots.

Revision ID: 0004_weekly_class_routine
Revises: 0003_learning_library
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa


revision = "0004_weekly_class_routine"
down_revision = "0003_learning_library"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "routine_slots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("subject", sa.String(length=32), nullable=False),
        sa.Column("start_time", sa.String(length=5), nullable=False),
        sa.Column("end_time", sa.String(length=5), nullable=False),
        sa.UniqueConstraint("weekday", "subject", name="uq_routine_slot_day_subject"),
        sa.CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_routine_slot_weekday"),
        sa.CheckConstraint("subject IN ('math', 'physical_science', 'life_science')", name="ck_routine_slot_subject"),
    )
    op.create_index("ix_routine_slots_weekday", "routine_slots", ["weekday"])


def downgrade():
    op.drop_index("ix_routine_slots_weekday", table_name="routine_slots")
    op.drop_table("routine_slots")
