"""Database models for administrators, students, and monthly fee records."""
from datetime import date, datetime, timezone
from decimal import Decimal

from flask_login import UserMixin
from sqlalchemy import CheckConstraint, UniqueConstraint
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


class AdminUser(UserMixin, db.Model):
    __tablename__ = "admin_users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(60), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    @property
    def account_type(self):
        return "admin"

    def get_id(self):
        return f"admin:{self.id}"

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Student(UserMixin, db.Model):
    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True)
    student_code = db.Column(db.String(24), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False, index=True)
    access_code_hash = db.Column(db.String(255), nullable=False)
    monthly_fee = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    payments = db.relationship(
        "FeeRecord", back_populates="student",
        cascade="all, delete-orphan", lazy="select",
    )

    @property
    def account_type(self):
        return "student"

    def get_id(self):
        return f"student:{self.id}"

    def set_access_code(self, access_code):
        self.access_code_hash = generate_password_hash(access_code)

    def check_access_code(self, access_code):
        return check_password_hash(self.access_code_hash, access_code)

    def __repr__(self):
        return f"<Student {self.student_code}>"


class FeeRecord(db.Model):
    __tablename__ = "fee_records"
    __table_args__ = (
        UniqueConstraint(
            "student_id", "academic_year", "month_number",
            name="uq_fee_record_student_year_month",
        ),
        CheckConstraint("month_number BETWEEN 1 AND 12", name="ck_fee_month_range"),
        CheckConstraint(
            "status IN ('paid', 'unpaid', 'not_started')",
            name="ck_fee_status",
        ),
        CheckConstraint("amount >= 0", name="ck_fee_amount_nonnegative"),
        CheckConstraint("paid_amount >= 0", name="ck_fee_paid_amount_nonnegative"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    academic_year = db.Column(db.Integer, nullable=False, index=True)
    month_number = db.Column(db.Integer, nullable=False)
    # amount is the fee due for this student and month; it is a historical snapshot.
    amount = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    # paid_amount is stored separately so part-payments do not overwrite the fee due.
    paid_amount = db.Column(
        db.Numeric(10, 2), nullable=False, default=Decimal("0.00"),
        server_default="0.00",
    )
    status = db.Column(db.String(20), nullable=False, default="not_started")
    paid_on = db.Column(db.Date, nullable=True)
    note = db.Column(db.String(250), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    student = db.relationship("Student", back_populates="payments")

    @property
    def balance_amount(self):
        return max(Decimal(self.amount or 0) - Decimal(self.paid_amount or 0), Decimal("0.00"))

    @property
    def display_status(self):
        due = Decimal(self.amount or 0)
        paid = Decimal(self.paid_amount or 0)
        if paid > 0 and due > 0 and paid < due:
            return "partial"
        if due > 0 and paid >= due:
            return "paid"
        return self.status

    def mark_paid(self, amount=None, paid_on=None):
        self.status = "paid"
        if amount is not None:
            self.paid_amount = amount
        else:
            self.paid_amount = self.amount
        self.paid_on = paid_on or date.today()

    def __repr__(self):
        return (
            f"<FeeRecord student={self.student_id} "
            f"year={self.academic_year} month={self.month_number}>"
        )
