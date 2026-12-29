"""Create admin, student and monthly fee tables.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "admin_users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(length=60), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_admin_users_username", "admin_users", ["username"], unique=True)

    op.create_table(
        "students",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("student_code", sa.String(length=24), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("access_code_hash", sa.String(length=255), nullable=False),
        sa.Column("monthly_fee", sa.Numeric(10, 2), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_students_student_code", "students", ["student_code"], unique=True)
    op.create_index("ix_students_full_name", "students", ["full_name"], unique=False)

    op.create_table(
        "fee_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("academic_year", sa.Integer(), nullable=False),
        sa.Column("month_number", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=True),
        sa.Column("note", sa.String(length=250), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("month_number BETWEEN 1 AND 12", name="ck_fee_month_range"),
        sa.CheckConstraint("status IN ('paid', 'unpaid', 'not_started')", name="ck_fee_status"),
        sa.CheckConstraint("amount >= 0", name="ck_fee_amount_nonnegative"),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "student_id", "academic_year", "month_number",
            name="uq_fee_record_student_year_month",
        ),
    )
    op.create_index("ix_fee_records_student_id", "fee_records", ["student_id"], unique=False)
    op.create_index("ix_fee_records_academic_year", "fee_records", ["academic_year"], unique=False)


def downgrade():
    op.drop_index("ix_fee_records_academic_year", table_name="fee_records")
    op.drop_index("ix_fee_records_student_id", table_name="fee_records")
    op.drop_table("fee_records")
    op.drop_index("ix_students_full_name", table_name="students")
    op.drop_index("ix_students_student_code", table_name="students")
    op.drop_table("students")
    op.drop_index("ix_admin_users_username", table_name="admin_users")
    op.drop_table("admin_users")
