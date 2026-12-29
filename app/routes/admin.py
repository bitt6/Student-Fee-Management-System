"""Admin-only student and fee management views."""
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func, or_

from ..extensions import db
from ..models import FeeRecord, Student

admin_bp = Blueprint("admin", __name__)
MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if getattr(current_user, "account_type", None) != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def money_value(raw, default=None):
    try:
        value = Decimal(str(raw).strip())
        if not value.is_finite() or value < 0:
            raise InvalidOperation
        return value.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return default


@admin_bp.get("/")
@admin_required
def dashboard():
    today = date.today()
    paid_query = FeeRecord.query.filter_by(
        academic_year=today.year, month_number=today.month, status="paid"
    )
    unpaid_count = FeeRecord.query.filter_by(
        academic_year=today.year, month_number=today.month, status="unpaid"
    ).count()
    collected = db.session.query(func.coalesce(func.sum(FeeRecord.amount), 0)).filter_by(
        academic_year=today.year, month_number=today.month, status="paid"
    ).scalar()
    return render_template(
        "admin/dashboard.html",
        total_students=Student.query.count(),
        active_students=Student.query.filter_by(is_active=True).count(),
        paid_count=paid_query.count(),
        unpaid_count=unpaid_count,
        collected=collected,
        month_name=MONTHS[today.month - 1],
    )


@admin_bp.get("/students")
@admin_required
def students():
    search = request.args.get("q", "").strip()
    query = Student.query
    if search:
        query = query.filter(or_(
            Student.full_name.ilike(f"%{search}%"),
            Student.student_code.ilike(f"%{search}%"),
        ))
    records = query.order_by(Student.is_active.desc(), Student.full_name.asc()).all()
    return render_template("admin/students.html", students=records, search=search)


@admin_bp.route("/students/new", methods=["GET", "POST"])
@admin_required
def new_student():
    if request.method == "POST":
        code = request.form.get("student_code", "").strip().upper()
        name = request.form.get("full_name", "").strip()
        access_code = request.form.get("access_code", "").strip()
        fee = money_value(request.form.get("monthly_fee"))
        if not code or len(code) > 24 or not name or len(name) > 120:
            flash("Enter a valid Student ID and student name.", "error")
        elif len(access_code) < 6:
            flash("Access Code must contain at least 6 characters.", "error")
        elif fee is None:
            flash("Monthly fee must be a valid non-negative amount.", "error")
        elif Student.query.filter_by(student_code=code).first():
            flash("That Student ID is already in use.", "error")
        else:
            student = Student(
                student_code=code, full_name=name, monthly_fee=fee, is_active=True,
            )
            student.set_access_code(access_code)
            db.session.add(student)
            db.session.flush()
            for month in range(1, 13):
                db.session.add(FeeRecord(
                    student_id=student.id, academic_year=date.today().year,
                    month_number=month, amount=fee, status="not_started",
                ))
            db.session.commit()
            flash(f"{name} was added. Share the Student ID and Access Code privately.", "success")
            return redirect(url_for("admin.student_fees", student_id=student.id))
    return render_template("admin/student_form.html", student=None)


@admin_bp.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_student(student_id):
    student = Student.query.get_or_404(student_id)
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        code = request.form.get("student_code", "").strip().upper()
        fee = money_value(request.form.get("monthly_fee"))
        new_access_code = request.form.get("access_code", "").strip()
        duplicate = Student.query.filter(
            Student.student_code == code, Student.id != student.id
        ).first()
        if not name or len(name) > 120 or not code or len(code) > 24:
            flash("Enter a valid Student ID and student name.", "error")
        elif duplicate:
            flash("That Student ID is already in use.", "error")
        elif fee is None:
            flash("Monthly fee must be a valid non-negative amount.", "error")
        elif new_access_code and len(new_access_code) < 6:
            flash("A new Access Code must contain at least 6 characters.", "error")
        else:
            old_fee = student.monthly_fee
            student.full_name = name
            student.student_code = code
            student.monthly_fee = fee
            student.is_active = request.form.get("is_active") == "on"
            if fee != old_fee:
                for fee_record in student.payments:
                    if fee_record.status != "paid":
                        fee_record.amount = fee
            if new_access_code:
                student.set_access_code(new_access_code)
            db.session.commit()
            flash("Student details updated.", "success")
            return redirect(url_for("admin.students"))
    return render_template("admin/student_form.html", student=student)


@admin_bp.post("/students/<int:student_id>/deactivate")
@admin_required
def deactivate_student(student_id):
    student = Student.query.get_or_404(student_id)
    student.is_active = False
    db.session.commit()
    flash("Student deactivated. Payment history has been kept.", "success")
    return redirect(url_for("admin.students"))


@admin_bp.get("/students/<int:student_id>/fees")
@admin_required
def student_fees(student_id):
    student = Student.query.get_or_404(student_id)
    year = request.args.get("year", type=int) or date.today().year
    records = {
        record.month_number: record
        for record in FeeRecord.query.filter_by(
            student_id=student.id, academic_year=year
        ).all()
    }
    return render_template(
        "admin/fees.html", student=student, year=year,
        months=MONTHS, records=records,
    )


@admin_bp.post("/students/<int:student_id>/fees/<int:year>/<int:month>")
@admin_required
def update_fee(student_id, year, month):
    if month < 1 or month > 12 or year < 2000 or year > 2200:
        abort(404)
    student = Student.query.get_or_404(student_id)
    record = FeeRecord.query.filter_by(
        student_id=student.id, academic_year=year, month_number=month
    ).first()
    if record is None:
        record = FeeRecord(
            student_id=student.id, academic_year=year,
            month_number=month, amount=student.monthly_fee, status="not_started",
        )
        db.session.add(record)

    status = request.form.get("status", "not_started")
    if status not in {"paid", "unpaid", "not_started"}:
        flash("Invalid payment status.", "error")
        return redirect(url_for("admin.student_fees", student_id=student.id, year=year))

    amount = money_value(request.form.get("amount"), default=student.monthly_fee)
    if amount is None:
        flash("Enter a valid payment amount.", "error")
        return redirect(url_for("admin.student_fees", student_id=student.id, year=year))

    paid_on = None
    if status == "paid":
        raw_date = request.form.get("paid_on", "").strip()
        try:
            paid_on = date.fromisoformat(raw_date) if raw_date else date.today()
        except ValueError:
            flash("Enter a valid payment date.", "error")
            return redirect(url_for("admin.student_fees", student_id=student.id, year=year))

    record.status = status
    record.amount = amount
    record.paid_on = paid_on
    record.note = request.form.get("note", "").strip()[:250] or None
    db.session.commit()
    flash(f"{MONTHS[month - 1]} {year} updated.", "success")
    return redirect(url_for("admin.student_fees", student_id=student.id, year=year))
