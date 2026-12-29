"""Database models for students and monthly fee records."""
from datetime import date, datetime, timezone
from sqlalchemy import CheckConstraint, UniqueConstraint
from .extensions import db


class Student(db.Model):
    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True)
    student_code = db.Column(db.String(24), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False, index=True)
    monthly_fee = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    payments = db.relationship("FeeRecord", back_populates="student", cascade="all, delete-orphan", lazy="select")

    def __repr__(self):
        return f"<Student {self.student_code}>"


class FeeRecord(db.Model):
    __tablename__ = "fee_records"
    __table_args__ = (
        UniqueConstraint("student_id", "academic_year", "month_number", name="uq_fee_record_student_year_month"),
        CheckConstraint("month_number BETWEEN 1 AND 12", name="ck_fee_month_range"),
        CheckConstraint("status IN ('paid', 'unpaid', 'not_started')", name="ck_fee_status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    academic_year = db.Column(db.Integer, nullable=False, index=True)
    month_number = db.Column(db.Integer, nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default="not_started")
    paid_on = db.Column(db.Date, nullable=True)
    note = db.Column(db.String(250), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    student = db.relationship("Student", back_populates="payments")

    def mark_paid(self, amount=None, paid_on=None):
        self.status = "paid"
        if amount is not None:
            self.amount = amount
        self.paid_on = paid_on or date.today()

    def __repr__(self):
        return f"<FeeRecord student={self.student_id} year={self.academic_year} month={self.month_number}>"
