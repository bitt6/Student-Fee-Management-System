"""Add topic/chapter hierarchy to Learning Library.

Revision ID: 0005_learning_topics
Revises: 0004_weekly_class_routine
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa


revision = "0005_learning_topics"
down_revision = "0004_weekly_class_routine"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "learning_topics",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("subject", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=False, server_default=""),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("subject", "title", name="uq_learning_topic_subject_title"),
        sa.CheckConstraint("subject IN ('math', 'physical_science', 'life_science')", name="ck_learning_topic_subject"),
    )
    op.create_index("ix_learning_topics_subject", "learning_topics", ["subject"])
    op.create_index("ix_learning_topics_is_published", "learning_topics", ["is_published"])
    with op.batch_alter_table("learning_resources") as batch_op:
        batch_op.add_column(sa.Column("topic_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_learning_resources_topic_id_learning_topics",
            "learning_topics", ["topic_id"], ["id"], ondelete="SET NULL",
        )
        batch_op.create_index("ix_learning_resources_topic_id", ["topic_id"])


def downgrade():
    with op.batch_alter_table("learning_resources") as batch_op:
        batch_op.drop_index("ix_learning_resources_topic_id")
        batch_op.drop_constraint("fk_learning_resources_topic_id_learning_topics", type_="foreignkey")
        batch_op.drop_column("topic_id")
    op.drop_index("ix_learning_topics_is_published", table_name="learning_topics")
    op.drop_index("ix_learning_topics_subject", table_name="learning_topics")
    op.drop_table("learning_topics")
