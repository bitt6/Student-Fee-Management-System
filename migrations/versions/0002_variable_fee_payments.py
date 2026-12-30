"""Add separate paid amount for partial monthly fee payments.

Revision ID: 0002_variable_fee_payments
Revises: 0001_initial_schema
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_variable_fee_payments"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade():
    # batch_alter_table keeps the migration compatible with SQLite and PostgreSQL.
    with op.batch_alter_table("fee_records") as batch_op:
        batch_op.add_column(
            sa.Column(
                "paid_amount",
                sa.Numeric(10, 2),
                nullable=False,
                server_default=sa.text("0.00"),
            )
        )
        batch_op.create_check_constraint(
            "ck_fee_paid_amount_nonnegative",
            "paid_amount >= 0",
        )

    # Before this migration, amount represented the full amount for records marked
    # Paid. Preserve those existing payments as fully paid during the transition.
    op.execute(
        sa.text(
            "UPDATE fee_records SET paid_amount = amount WHERE status = 'paid'"
        )
    )


def downgrade():
    with op.batch_alter_table("fee_records") as batch_op:
        batch_op.drop_constraint(
            "ck_fee_paid_amount_nonnegative", type_="check"
        )
        batch_op.drop_column("paid_amount")
