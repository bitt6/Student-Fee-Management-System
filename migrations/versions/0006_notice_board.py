"""Add the administrator-managed Notice Board.

Revision ID: 0006_notice_board
Revises: 0005_learning_topics
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa


revision = "0006_notice_board"
down_revision = "0005_learning_topics"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "notices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_notices_is_published", "notices", ["is_published"])
    op.create_index("ix_notices_created_at", "notices", ["created_at"])


def downgrade():
    op.drop_index("ix_notices_created_at", table_name="notices")
    op.drop_index("ix_notices_is_published", table_name="notices")
    op.drop_table("notices")
