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


class LearningTopic(db.Model):
    """A chapter or topic inside a subject's learning library."""

    __tablename__ = "learning_topics"
    __table_args__ = (
        UniqueConstraint("subject", "title", name="uq_learning_topic_subject_title"),
        CheckConstraint(
            "subject IN ('math', 'physical_science', 'life_science')",
            name="ck_learning_topic_subject",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    subject = db.Column(db.String(32), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.String(1000), nullable=False, default="")
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    is_published = db.Column(db.Boolean, nullable=False, default=True, index=True)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    resources = db.relationship("LearningResource", back_populates="topic", lazy="select")


class LearningResource(db.Model):
    """A private R2-backed learning file shown to signed-in students."""

    __tablename__ = "learning_resources"
    __table_args__ = (
        CheckConstraint(
            "subject IN ('math', 'physical_science', 'life_science')",
            name="ck_learning_resource_subject",
        ),
        CheckConstraint(
            "resource_type IN ('lecture', 'pdf', 'suggestion')",
            name="ck_learning_resource_type",
        ),
        CheckConstraint("file_size_bytes > 0", name="ck_learning_resource_file_size"),
    )

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False, index=True)
    description = db.Column(db.String(1000), nullable=False, default="")
    subject = db.Column(db.String(32), nullable=False, index=True)
    topic_id = db.Column(db.Integer, db.ForeignKey("learning_topics.id", ondelete="SET NULL"), nullable=True, index=True)
    resource_type = db.Column(db.String(20), nullable=False, index=True)
    original_filename = db.Column(db.String(255), nullable=False)
    object_key = db.Column(db.String(512), nullable=False, unique=True)
    content_type = db.Column(db.String(120), nullable=False)
    file_size_bytes = db.Column(db.BigInteger, nullable=False)
    is_published = db.Column(db.Boolean, nullable=False, default=True, index=True)
    uploaded_by_admin_id = db.Column(
        db.Integer, db.ForeignKey("admin_users.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), index=True,
    )

    uploaded_by = db.relationship("AdminUser", lazy="joined")
    topic = db.relationship("LearningTopic", back_populates="resources")

    @property
    def file_size_label(self):
        size = float(self.file_size_bytes or 0)
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024 or unit == "GB":
                return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
            size /= 1024
        return f"{size:.1f} GB"

    def __repr__(self):
        return f"<LearningResource {self.id}: {self.title}>"


class RoutineSlot(db.Model):
    """One subject lesson in the weekly class timetable."""

    __tablename__ = "routine_slots"
    __table_args__ = (
        UniqueConstraint("weekday", "subject", name="uq_routine_slot_day_subject"),
        CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_routine_slot_weekday"),
        CheckConstraint(
            "subject IN ('math', 'physical_science', 'life_science')",
            name="ck_routine_slot_subject",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    weekday = db.Column(db.Integer, nullable=False, index=True)  # Monday=0 ... Sunday=6
    subject = db.Column(db.String(32), nullable=False)
    start_time = db.Column(db.String(5), nullable=False)
    end_time = db.Column(db.String(5), nullable=False)

    def __repr__(self):
        return f"<RoutineSlot day={self.weekday} subject={self.subject}>"

    @property
    def start_time_display(self):
        return datetime.strptime(self.start_time, "%H:%M").strftime("%I:%M %p").lstrip("0")

    @property
    def end_time_display(self):
        return datetime.strptime(self.end_time, "%H:%M").strftime("%I:%M %p").lstrip("0")


class Notice(db.Model):
    """A notice published by an administrator for signed-in students."""

    __tablename__ = "notices"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False)
    body = db.Column(db.Text, nullable=False)
    is_published = db.Column(db.Boolean, nullable=False, default=True, index=True)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), index=True,
    )

    def __repr__(self):
        return f"<Notice {self.id}: {self.title}>"
