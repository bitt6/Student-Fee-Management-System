"""Admin-only student and fee management views."""
from datetime import date, datetime
import os
import uuid
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func, or_
from werkzeug.utils import secure_filename

from ..extensions import db
from ..models import FeeRecord, LearningResource, LearningTopic, Notice, RoutineSlot, Student
from ..storage import StorageNotConfigured, get_r2_bucket, get_r2_client, r2_is_configured

admin_bp = Blueprint("admin", __name__)
MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]
FEE_STATUSES = {"paid", "unpaid", "not_started"}
DEFAULT_MONTHLY_FEE = Decimal("600.00")
ROUTINE_WEEKDAYS = [
    {"index": 0, "name": "Monday", "short": "MON"},
    {"index": 1, "name": "Tuesday", "short": "TUE"},
    {"index": 2, "name": "Wednesday", "short": "WED"},
    {"index": 3, "name": "Thursday", "short": "THU"},
    {"index": 4, "name": "Friday", "short": "FRI"},
    {"index": 5, "name": "Saturday", "short": "SAT"},
    {"index": 6, "name": "Sunday", "short": "SUN"},
]
ROUTINE_SUBJECTS = {
    "math": "Math",
    "physical_science": "Physical Science",
    "life_science": "Life Science",
}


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
    summary = month_summary(today.year, today.month)
    return render_template(
        "admin/dashboard.html",
        total_students=Student.query.count(),
        active_students=Student.query.filter_by(is_active=True).count(),
        inactive_students=Student.query.filter_by(is_active=False).count(),
        month_name=MONTHS[today.month - 1],
        summary=summary,
    )


def routine_time_from_form(weekday, subject, edge):
    hour = request.form.get(f"{edge}_hour_{weekday}_{subject}", "").strip()
    minute = request.form.get(f"{edge}_minute_{weekday}_{subject}", "").strip()
    period = request.form.get(f"{edge}_period_{weekday}_{subject}", "").strip().upper()
    if hour not in {f"{value:02d}" for value in range(1, 13)}:
        raise ValueError("Choose an hour from 1 to 12.")
    if minute not in {f"{value:02d}" for value in range(0, 60, 5)}:
        raise ValueError("Choose a valid minute.")
    if period not in {"AM", "PM"}:
        raise ValueError("Choose AM or PM.")
    return datetime.strptime(f"{hour}:{minute} {period}", "%I:%M %p").strftime("%H:%M")


def routine_time_parts(value):
    parsed = datetime.strptime(value, "%H:%M")
    return {
        "hour": parsed.strftime("%I"),
        "minute": parsed.strftime("%M"),
        "period": parsed.strftime("%p"),
    }


@admin_bp.route("/routine", methods=["GET", "POST"])
@admin_required
def routine():
    if request.method == "POST":
        new_slots = []
        error_message = None
        for day in ROUTINE_WEEKDAYS:
            weekday = day["index"]
            selected = list(dict.fromkeys(request.form.getlist(f"subjects_{weekday}")))
            if any(subject not in ROUTINE_SUBJECTS for subject in selected):
                error_message = "Choose only the three listed subjects."
                break
            for subject in selected:
                try:
                    start_time = routine_time_from_form(weekday, subject, "start")
                    end_time = routine_time_from_form(weekday, subject, "end")
                except ValueError:
                    error_message = f"Choose a valid hour, minute and AM/PM for {day['name']} · {ROUTINE_SUBJECTS[subject]}."
                    break
                if datetime.strptime(end_time, "%H:%M") <= datetime.strptime(start_time, "%H:%M"):
                    error_message = f"End time must be later than start time for {day['name']} · {ROUTINE_SUBJECTS[subject]}."
                    break
                new_slots.append(RoutineSlot(
                    weekday=weekday, subject=subject,
                    start_time=start_time, end_time=end_time,
                ))
            if error_message:
                break

        if error_message:
            flash(error_message, "error")
        else:
            RoutineSlot.query.delete()
            db.session.add_all(new_slots)
            db.session.commit()
            flash("Weekly class routine saved. Students can now view the updated timetable.", "success")
            return redirect(url_for("admin.routine"))

    existing = RoutineSlot.query.order_by(
        RoutineSlot.weekday.asc(), RoutineSlot.start_time.asc()
    ).all()
    schedule = {day["index"]: [] for day in ROUTINE_WEEKDAYS}
    time_values = {}
    for slot in existing:
        schedule[slot.weekday].append(slot)
        key = f"{slot.weekday}-{slot.subject}"
        time_values[key] = {
            "start": routine_time_parts(slot.start_time),
            "end": routine_time_parts(slot.end_time),
        }
    return render_template(
        "admin/routine.html", weekdays=ROUTINE_WEEKDAYS,
        subjects=ROUTINE_SUBJECTS, schedule=schedule, time_values=time_values,
    )


@admin_bp.get("/students")
@admin_required
def students():
    search = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "all").strip().lower()
    query = Student.query
    if status_filter == "active":
        query = query.filter_by(is_active=True)
    elif status_filter == "inactive":
        query = query.filter_by(is_active=False)
    else:
        status_filter = "all"
    if search:
        query = query.filter(or_(
            Student.full_name.ilike(f"%{search}%"),
            Student.student_code.ilike(f"%{search}%"),
        ))
    records = query.order_by(Student.is_active.desc(), Student.full_name.asc()).all()
    return render_template(
        "admin/students.html",
        students=records,
        search=search,
        status_filter=status_filter,
        active_count=Student.query.filter_by(is_active=True).count(),
        inactive_count=Student.query.filter_by(is_active=False).count(),
        total_count=Student.query.count(),
    )


def month_summary(year, month):
    """Summarise active students' current obligation and real money received."""
    active_students = Student.query.filter_by(is_active=True).all()
    records = FeeRecord.query.filter_by(academic_year=year, month_number=month).all()
    record_map = {record.student_id: record for record in records}
    summary = {
        "expected": Decimal("0.00"), "collected": Decimal("0.00"),
        "pending": Decimal("0.00"), "paid_count": 0, "unpaid_count": 0,
        "partial_count": 0, "not_started_count": 0,
    }
    for student in active_students:
        record = record_map.get(student.id)
        due = Decimal(record.amount if record else (student.monthly_fee or 0))
        paid = (Decimal(record.paid_amount or 0) if Decimal(record.paid_amount or 0) > 0 else Decimal(record.amount or 0)) if record and record.status == "paid" else (Decimal(record.paid_amount or 0) if record else Decimal("0.00"))
        summary["expected"] += due
        summary["collected"] += paid
        summary["pending"] += max(due - paid, Decimal("0.00"))
        if due > 0 and paid >= due:
            summary["paid_count"] += 1
        elif paid > 0:
            summary["partial_count"] += 1
        elif record and record.status == "unpaid":
            summary["unpaid_count"] += 1
        else:
            summary["not_started_count"] += 1
    return summary


@admin_bp.get("/fees")
@admin_required
def fee_report():
    today = date.today()
    year = request.args.get("year", type=int) or today.year
    month = request.args.get("month", type=int) or today.month
    if year < 2000 or year > 2200:
        year = today.year
    if month < 1 or month > 12:
        month = today.month
    search = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "all").strip().lower()
    if status_filter not in FEE_STATUSES | {"all", "partial"}:
        status_filter = "all"
    query = Student.query
    if search:
        query = query.filter(or_(
            Student.full_name.ilike(f"%{search}%"),
            Student.student_code.ilike(f"%{search}%"),
        ))
    students = query.order_by(Student.is_active.desc(), Student.full_name.asc()).all()
    records = FeeRecord.query.filter_by(academic_year=year, month_number=month).all()
    record_map = {record.student_id: record for record in records}
    rows = []
    for student in students:
        record = record_map.get(student.id)
        due = Decimal(record.amount if record else (student.monthly_fee or 0))
        paid = (Decimal(record.paid_amount or 0) if Decimal(record.paid_amount or 0) > 0 else Decimal(record.amount or 0)) if record and record.status == "paid" else (Decimal(record.paid_amount or 0) if record else Decimal("0.00"))
        if due > 0 and paid >= due:
            status = "paid"
        elif paid > 0:
            status = "partial"
        elif record and record.status == "unpaid":
            status = "unpaid"
        else:
            status = "not_started"
        if status_filter != "all" and status != status_filter:
            continue
        rows.append({
            "student": student, "record": record, "amount": due,
            "paid": paid, "balance": max(due - paid, Decimal("0.00")),
            "status": status,
        })
    return render_template(
        "admin/fees_overview.html",
        rows=rows, year=year, month=month, month_name=MONTHS[month - 1],
        status_filter=status_filter, search=search,
        years=range(max(2000, today.year - 5), min(2200, today.year + 2) + 1),
        summary=month_summary(year, month),
    )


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
                    month_number=month, amount=fee, paid_amount=Decimal("0.00"),
                    status="not_started",
                ))
            db.session.commit()
            flash(f"{name} was added. Share the Student ID and Access Code privately.", "success")
            return redirect(url_for("admin.student_fees", student_id=student.id))
    return render_template("admin/student_form.html", student=None, default_monthly_fee=DEFAULT_MONTHLY_FEE)


@admin_bp.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_student(student_id):
    student = db.get_or_404(Student, student_id)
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
            today = date.today()
            student.full_name = name
            student.student_code = code
            student.monthly_fee = fee
            student.is_active = request.form.get("is_active") == "on"
            if fee != old_fee:
                # A new default fee affects future months only. Historical and current
                # month records, plus any month with money already received, stay intact.
                for fee_record in student.payments:
                    is_future = (fee_record.academic_year, fee_record.month_number) > (
                        today.year, today.month
                    )
                    if is_future and fee_record.status != "paid" and Decimal(fee_record.paid_amount or 0) == 0:
                        fee_record.amount = fee
            if new_access_code:
                student.set_access_code(new_access_code)
            db.session.commit()
            flash("Student details updated. The new monthly fee applies to future months only.", "success")
            return redirect(url_for("admin.students"))
    return render_template("admin/student_form.html", student=student, default_monthly_fee=DEFAULT_MONTHLY_FEE)


@admin_bp.post("/students/<int:student_id>/deactivate")
@admin_required
def deactivate_student(student_id):
    student = db.get_or_404(Student, student_id)
    student.is_active = False
    db.session.commit()
    flash("Student deactivated. Payment history has been kept.", "success")
    return redirect(url_for("admin.students"))


@admin_bp.get("/students/<int:student_id>/fees")
@admin_required
def student_fees(student_id):
    student = db.get_or_404(Student, student_id)
    year = request.args.get("year", type=int) or date.today().year
    records = {
        record.month_number: record
        for record in FeeRecord.query.filter_by(
            student_id=student.id, academic_year=year
        ).all()
    }
    year_records = list(records.values())
    total_due = sum((Decimal(item.amount or 0) for item in year_records), Decimal("0.00"))
    total_paid = sum((Decimal(item.paid_amount or 0) for item in year_records), Decimal("0.00"))
    total_balance = max(total_due - total_paid, Decimal("0.00"))
    return render_template(
        "admin/fees.html", student=student, year=year,
        months=MONTHS, records=records,
        total_due=total_due, total_paid=total_paid, total_balance=total_balance,
    )


@admin_bp.post("/students/<int:student_id>/fees/<int:year>/<int:month>")
@admin_required
def update_fee(student_id, year, month):
    if month < 1 or month > 12 or year < 2000 or year > 2200:
        abort(404)
    student = db.get_or_404(Student, student_id)
    record = FeeRecord.query.filter_by(
        student_id=student.id, academic_year=year, month_number=month
    ).first()
    if record is None:
        record = FeeRecord(
            student_id=student.id, academic_year=year,
            month_number=month, amount=student.monthly_fee,
            paid_amount=Decimal("0.00"), status="not_started",
        )
        db.session.add(record)

    requested_status = request.form.get("status", "not_started")
    if requested_status not in {"paid", "unpaid", "not_started"}:
        flash("Invalid payment status.", "error")
        return redirect(url_for("admin.student_fees", student_id=student.id, year=year))

    due_raw = request.form.get("amount_due")
    if due_raw is None:  # Backward compatibility with the previous form field.
        due_raw = request.form.get("amount")
    due_amount = money_value(
        due_raw, default=Decimal(record.amount or student.monthly_fee)
    )
    paid_raw = request.form.get("paid_amount")
    if paid_raw is None:
        paid_amount = (
            due_amount if requested_status == "paid"
            else Decimal(record.paid_amount or 0)
        )
    else:
        paid_amount = money_value(
            paid_raw, default=Decimal(record.paid_amount or 0)
        )

    if due_amount is None or paid_amount is None:
        flash("Enter valid non-negative fee and payment amounts.", "error")
        return redirect(url_for("admin.student_fees", student_id=student.id, year=year))
    if paid_amount > due_amount:
        flash("The amount received cannot be greater than the fee due.", "error")
        return redirect(url_for("admin.student_fees", student_id=student.id, year=year))

    if requested_status == "paid" and paid_amount == 0 and due_amount > 0:
        paid_amount = due_amount

    if due_amount > 0 and paid_amount >= due_amount:
        status = "paid"
    elif paid_amount > 0:
        # Keep the stored enum compatible with old databases. The UI derives PARTIAL
        # from paid_amount < amount, so no existing status constraint needs rewriting.
        status = "unpaid"
    else:
        status = requested_status

    paid_on = None
    if paid_amount > 0:
        raw_date = request.form.get("paid_on", "").strip()
        try:
            paid_on = date.fromisoformat(raw_date) if raw_date else (record.paid_on or date.today())
        except ValueError:
            flash("Enter a valid payment date.", "error")
            return redirect(url_for("admin.student_fees", student_id=student.id, year=year))

    record.amount = due_amount
    record.paid_amount = paid_amount
    record.status = status
    record.paid_on = paid_on
    record.note = request.form.get("note", "").strip()[:250] or None
    db.session.commit()
    flash(f"{MONTHS[month - 1]} {year} updated.", "success")
    return redirect(url_for("admin.student_fees", student_id=student.id, year=year))


# Learning Library -----------------------------------------------------------
LIBRARY_SUBJECTS = {
    "math": "Math",
    "physical_science": "Physical Science",
    "life_science": "Life Science",
}
LIBRARY_TYPES = {
    "lecture": "Lecture",
    "pdf": "PDF",
    "suggestion": "Suggestion",
}
LIBRARY_EXTENSIONS = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".m4v": "video/x-m4v",
    ".pdf": "application/pdf",
}
LIBRARY_MAX_VIDEO_BYTES = 1024 * 1024 * 1024
LIBRARY_MAX_PDF_BYTES = 100 * 1024 * 1024


def _valid_library_upload(filename, resource_type, file_size):
    safe_name = secure_filename(filename or "")
    extension = ("." + safe_name.rsplit(".", 1)[-1].lower()) if "." in safe_name else ""
    if resource_type == "lecture" and extension not in {".mp4", ".webm", ".mov", ".m4v"}:
        return None, None, "Lecture files must be MP4, WebM, MOV or M4V videos."
    if resource_type in {"pdf", "suggestion"} and extension != ".pdf":
        return None, None, "PDF and Suggestion resources must be PDF files."
    if extension not in LIBRARY_EXTENSIONS:
        return None, None, "This file type is not supported."
    limit = LIBRARY_MAX_VIDEO_BYTES if resource_type == "lecture" else LIBRARY_MAX_PDF_BYTES
    if file_size <= 0 or file_size > limit:
        limit_label = "1 GB" if resource_type == "lecture" else "100 MB"
        return None, None, f"File size must be between 1 byte and {limit_label}."
    return safe_name, LIBRARY_EXTENSIONS[extension], None


@admin_bp.post("/library/topics")
@admin_required
def create_library_topic():
    subject = request.form.get("subject", "").strip()
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    if subject not in LIBRARY_SUBJECTS:
        flash("Choose a valid subject for this topic.", "error")
    elif not title or len(title) > 160:
        flash("Topic name must contain 1–160 characters.", "error")
    elif len(description) > 1000:
        flash("Topic description must be 1,000 characters or fewer.", "error")
    elif LearningTopic.query.filter_by(subject=subject, title=title).first():
        flash("This topic already exists in the selected subject.", "warning")
    else:
        db.session.add(LearningTopic(
            subject=subject, title=title, description=description,
            sort_order=LearningTopic.query.filter_by(subject=subject).count(),
            is_published=True,
        ))
        db.session.commit()
        flash(f"{title} topic was created. You can now add its Lectures, PDFs and Suggestions.", "success")
    return redirect(url_for("admin.library"))


@admin_bp.get("/library")
@admin_required
def library():
    subject_filter = request.args.get("subject", "all").strip()
    type_filter = request.args.get("type", "all").strip()
    query = LearningResource.query
    if subject_filter in LIBRARY_SUBJECTS:
        query = query.filter_by(subject=subject_filter)
    else:
        subject_filter = "all"
    if type_filter in LIBRARY_TYPES:
        query = query.filter_by(resource_type=type_filter)
    else:
        type_filter = "all"
    resources = query.order_by(LearningResource.created_at.desc()).all()
    topics = LearningTopic.query.order_by(
        LearningTopic.subject.asc(), LearningTopic.sort_order.asc(), LearningTopic.title.asc()
    ).all()
    return render_template(
        "admin/library.html",
        resources=resources,
        topics=topics,
        subject_filter=subject_filter,
        type_filter=type_filter,
        subjects=LIBRARY_SUBJECTS,
        resource_types=LIBRARY_TYPES,
        storage_ready=r2_is_configured(),
        lecture_limit_mb=1024,
        pdf_limit_mb=100,
    )


@admin_bp.post("/library/upload-url")
@admin_required
def library_upload_url():
    payload = request.get_json(silent=True) or {}
    filename = str(payload.get("filename", "")).strip()
    subject = str(payload.get("subject", "")).strip()
    resource_type = str(payload.get("resource_type", "")).strip()
    try:
        file_size = int(payload.get("file_size", 0))
        topic_id = int(payload.get("topic_id", 0))
    except (TypeError, ValueError):
        return jsonify(error="Choose a topic and enter a valid file size."), 400

    topic = db.session.get(LearningTopic, topic_id)
    if subject not in LIBRARY_SUBJECTS or resource_type not in LIBRARY_TYPES:
        return jsonify(error="Choose a valid subject and content type."), 400
    if not topic or topic.subject != subject or not topic.is_published:
        return jsonify(error="Choose a topic that belongs to the selected subject."), 400
    safe_name, content_type, error = _valid_library_upload(filename, resource_type, file_size)
    if error:
        return jsonify(error=error), 400

    try:
        bucket = get_r2_bucket()
        client = get_r2_client()
        suffix = safe_name.rsplit(".", 1)[-1].lower()
        object_key = f"learning/{subject}/{topic_id}/{resource_type}/{uuid.uuid4().hex}.{suffix}"
        upload_url = client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": bucket,
                "Key": object_key,
                "ContentType": content_type,
            },
            ExpiresIn=900,
        )
    except StorageNotConfigured as exc:
        return jsonify(error=str(exc)), 503
    except Exception:
        current_app.logger.exception("Unable to create R2 upload URL")
        return jsonify(error="Cloud storage could not prepare the upload. Try again."), 502

    return jsonify(
        upload_url=upload_url,
        object_key=object_key,
        topic_id=topic_id,
        headers={"Content-Type": content_type},
        content_type=content_type,
        max_bytes=LIBRARY_MAX_VIDEO_BYTES if resource_type == "lecture" else LIBRARY_MAX_PDF_BYTES,
    )


@admin_bp.post("/library")
@admin_required
def create_library_resource():
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    subject = request.form.get("subject", "").strip()
    resource_type = request.form.get("resource_type", "").strip()
    topic_id = request.form.get("topic_id", type=int)
    topic = db.session.get(LearningTopic, topic_id) if topic_id else None
    original_filename = request.form.get("original_filename", "").strip()
    object_key = request.form.get("object_key", "").strip()

    if not title or len(title) > 160:
        flash("Enter a title using 1–160 characters.", "error")
        return redirect(url_for("admin.library"))
    if len(description) > 1000:
        flash("Description must be 1,000 characters or fewer.", "error")
        return redirect(url_for("admin.library"))
    if subject not in LIBRARY_SUBJECTS or resource_type not in LIBRARY_TYPES:
        flash("Choose a valid subject and content type.", "error")
        return redirect(url_for("admin.library"))
    if not topic or topic.subject != subject or not topic.is_published:
        flash("Choose a valid topic for this subject before uploading.", "error")
        return redirect(url_for("admin.library"))

    safe_name, expected_type, error = _valid_library_upload(
        original_filename, resource_type, 1
    )
    if error:
        flash(error, "error")
        return redirect(url_for("admin.library"))
    expected_prefix = f"learning/{subject}/{topic.id}/{resource_type}/"
    if not object_key.startswith(expected_prefix) or ".." in object_key or len(object_key) > 512:
        flash("The uploaded file reference is invalid. Please upload it again.", "error")
        return redirect(url_for("admin.library"))

    try:
        client = get_r2_client()
        bucket = get_r2_bucket()
        stored = client.head_object(Bucket=bucket, Key=object_key)
        size_bytes = int(stored.get("ContentLength", 0))
        stored_type = stored.get("ContentType", "")
        _safe_name, _expected, error = _valid_library_upload(
            safe_name, resource_type, size_bytes
        )
        if error or stored_type != expected_type:
            client.delete_object(Bucket=bucket, Key=object_key)
            flash(error or "Uploaded file type did not match the selected content type.", "error")
            return redirect(url_for("admin.library"))
    except StorageNotConfigured as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.library"))
    except Exception:
        current_app.logger.exception("Unable to verify uploaded R2 object")
        flash("We could not verify the uploaded file in cloud storage. Try again.", "error")
        return redirect(url_for("admin.library"))

    resource = LearningResource(
        title=title,
        description=description,
        subject=subject,
        topic_id=topic.id,
        resource_type=resource_type,
        original_filename=safe_name,
        object_key=object_key,
        content_type=expected_type,
        file_size_bytes=size_bytes,
        is_published=True,
        uploaded_by_admin_id=current_user.id,
    )
    db.session.add(resource)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unable to save learning resource metadata")
        flash("The file uploaded, but its library record could not be saved. Please retry or remove the orphaned file.", "error")
        return redirect(url_for("admin.library"))

    flash(f"{title} was added to the Learning Library.", "success")
    return redirect(url_for("admin.library", subject=subject, type=resource_type))


@admin_bp.post("/library/<int:resource_id>/delete")
@admin_required
def delete_library_resource(resource_id):
    resource = db.get_or_404(LearningResource, resource_id)

    # Preserve the actual file in encrypted Google Drive storage before deleting
    # the only live R2 copy. If Drive backup fails, leave the resource untouched.
    if os.getenv("BACKUP_ENABLED", "").lower() in {"1", "true", "yes"}:
        try:
            from backup.core import preserve_asset
            preserve_asset(resource.object_key)
        except Exception:
            current_app.logger.exception(
                "Could not preserve learning resource before deletion"
            )
            flash(
                "Google Drive backup could not be completed. The file was not deleted.",
                "error",
            )
            return redirect(url_for("admin.library"))

    try:
        get_r2_client().delete_object(
            Bucket=get_r2_bucket(),
            Key=resource.object_key,
        )
    except StorageNotConfigured as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.library"))
    except Exception:
        current_app.logger.exception("Unable to delete learning resource object")
        flash("The stored file could not be deleted. The library record was kept.", "error")
        return redirect(url_for("admin.library"))

    db.session.delete(resource)
    db.session.commit()
    flash(f"{resource.title} was removed from the Learning Library.", "success")
    return redirect(url_for("admin.library"))



# Notice Board ---------------------------------------------------------------
@admin_bp.route("/notices", methods=["GET", "POST"])
@admin_required
def notices():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        body = request.form.get("body", "").strip()
        if not title or len(title) > 160:
            flash("Notice title must contain 1–160 characters.", "error")
        elif not body or len(body) > 5000:
            flash("Notice text must contain 1–5,000 characters.", "error")
        else:
            db.session.add(Notice(title=title, body=body, is_published=True))
            db.session.commit()
            flash("Notice published. Students can now see it on their dashboard.", "success")
            return redirect(url_for("admin.notices"))

    notice_list = Notice.query.order_by(Notice.created_at.desc(), Notice.id.desc()).all()
    return render_template("admin/notices.html", notices=notice_list)


@admin_bp.post("/notices/<int:notice_id>/toggle")
@admin_required
def toggle_notice(notice_id):
    notice = db.get_or_404(Notice, notice_id)
    notice.is_published = not notice.is_published
    db.session.commit()
    flash(
        "Notice published." if notice.is_published else "Notice unpublished.",
        "success",
    )
    return redirect(url_for("admin.notices"))


@admin_bp.post("/notices/<int:notice_id>/delete")
@admin_required
def delete_notice(notice_id):
    notice = db.get_or_404(Notice, notice_id)
    db.session.delete(notice)
    db.session.commit()
    flash("Notice deleted.", "success")
    return redirect(url_for("admin.notices"))
