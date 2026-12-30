"""Create the private learning library resource catalog.

Revision ID: 0003_learning_library
Revises: 0002_variable_fee_payments
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa


revision = "0003_learning_library"
down_revision = "0002_variable_fee_payments"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "learning_resources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=False, server_default=""),
        sa.Column("subject", sa.String(length=32), nullable=False),
        sa.Column("resource_type", sa.String(length=20), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("object_key", sa.String(length=512), nullable=False, unique=True),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("uploaded_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("subject IN ('math', 'physical_science', 'life_science')", name="ck_learning_resource_subject"),
        sa.CheckConstraint("resource_type IN ('lecture', 'pdf', 'suggestion')", name="ck_learning_resource_type"),
        sa.CheckConstraint("file_size_bytes > 0", name="ck_learning_resource_file_size"),
    )
    op.create_index("ix_learning_resources_title", "learning_resources", ["title"])
    op.create_index("ix_learning_resources_subject", "learning_resources", ["subject"])
    op.create_index("ix_learning_resources_resource_type", "learning_resources", ["resource_type"])
    op.create_index("ix_learning_resources_is_published", "learning_resources", ["is_published"])
    op.create_index("ix_learning_resources_uploaded_by_admin_id", "learning_resources", ["uploaded_by_admin_id"])
    op.create_index("ix_learning_resources_created_at", "learning_resources", ["created_at"])


def downgrade():
    op.drop_index("ix_learning_resources_created_at", table_name="learning_resources")
    op.drop_index("ix_learning_resources_uploaded_by_admin_id", table_name="learning_resources")
    op.drop_index("ix_learning_resources_is_published", table_name="learning_resources")
    op.drop_index("ix_learning_resources_resource_type", table_name="learning_resources")
    op.drop_index("ix_learning_resources_subject", table_name="learning_resources")
    op.drop_index("ix_learning_resources_title", table_name="learning_resources")
    op.drop_table("learning_resources")
