"""Student self-service dashboard. A student can only access their own session record."""
from datetime import date
from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..models import FeeRecord, LearningResource, RoutineSlot
from ..storage import StorageNotConfigured, get_r2_bucket, get_r2_client

student_bp = Blueprint("student", __name__)
WEEKDAYS = [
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


def weekly_schedule():
    result = {day["index"]: [] for day in WEEKDAYS}
    slots = RoutineSlot.query.order_by(
        RoutineSlot.weekday.asc(), RoutineSlot.start_time.asc()
    ).all()
    for slot in slots:
        result[slot.weekday].append(slot)
    return result


MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


@student_bp.get("/")
@login_required
def dashboard():
    if getattr(current_user, "account_type", None) != "student":
        abort(403)
    year = date.today().year
    records = {
        item.month_number: item
        for item in FeeRecord.query.filter_by(
            student_id=current_user.id, academic_year=year
        ).all()
    }
    return render_template(
        "student/dashboard.html",
        student=current_user,
        year=year,
        months=MONTHS,
        records=records,
        weekdays=WEEKDAYS,
        schedule=weekly_schedule(),
        routine_subjects=ROUTINE_SUBJECTS,
        has_any_routine=RoutineSlot.query.count() > 0,
    )


@student_bp.get("/routine")
@login_required
def class_routine():
    if getattr(current_user, "account_type", None) != "student":
        abort(403)
    return render_template(
        "student/routine.html",
        student=current_user,
        weekdays=WEEKDAYS,
        schedule=weekly_schedule(),
        routine_subjects=ROUTINE_SUBJECTS,
        has_any_routine=RoutineSlot.query.count() > 0,
    )


LIBRARY_SUBJECTS = {
    "math": "Math",
    "physical_science": "Physical Science",
    "life_science": "Life Science",
}
LIBRARY_TYPES = {
    "lecture": "Lectures",
    "pdf": "PDFs",
    "suggestion": "Suggestions",
}


@student_bp.get("/library")
@login_required
def learning_library():
    if getattr(current_user, "account_type", None) != "student":
        abort(403)
    subject_filter = request.args.get("subject", "all").strip()
    type_filter = request.args.get("type", "all").strip()
    query = LearningResource.query.filter_by(is_published=True)
    if subject_filter in LIBRARY_SUBJECTS:
        query = query.filter_by(subject=subject_filter)
    else:
        subject_filter = "all"
    if type_filter in LIBRARY_TYPES:
        query = query.filter_by(resource_type=type_filter)
    else:
        type_filter = "all"
    resources = query.order_by(LearningResource.created_at.desc()).all()
    counts = {}
    for key in LIBRARY_TYPES:
        count_query = LearningResource.query.filter_by(
            is_published=True, resource_type=key
        )
        if subject_filter in LIBRARY_SUBJECTS:
            count_query = count_query.filter_by(subject=subject_filter)
        counts[key] = count_query.count()
    return render_template(
        "student/library.html",
        resources=resources,
        subject_filter=subject_filter,
        type_filter=type_filter,
        subjects=LIBRARY_SUBJECTS,
        resource_types=LIBRARY_TYPES,
        counts=counts,
    )


@student_bp.get("/library/<int:resource_id>")
@login_required
def learning_resource_detail(resource_id):
    if getattr(current_user, "account_type", None) != "student":
        abort(403)
    resource = LearningResource.query.filter_by(
        id=resource_id, is_published=True
    ).first_or_404()
    return render_template(
        "student/resource_detail.html",
        resource=resource,
        file_url=url_for("student.learning_resource_file", resource_id=resource.id),
        download_url=url_for(
            "student.learning_resource_file",
            resource_id=resource.id,
            download=1,
        ),
    )


@student_bp.get("/library/<int:resource_id>/file")
@login_required
def learning_resource_file(resource_id):
    if getattr(current_user, "account_type", None) != "student":
        abort(403)
    resource = LearningResource.query.filter_by(
        id=resource_id, is_published=True
    ).first_or_404()
    download = request.args.get("download") == "1"
    safe_name = resource.original_filename.replace('"', "").replace("\\", "_")
    disposition = f'attachment; filename="{safe_name}"' if download else f'inline; filename="{safe_name}"'
    try:
        client = get_r2_client()
        signed_url = client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": get_r2_bucket(),
                "Key": resource.object_key,
                "ResponseContentType": resource.content_type,
                "ResponseContentDisposition": disposition,
            },
            ExpiresIn=900,
        )
    except StorageNotConfigured as exc:
        current_app.logger.warning("Learning file requested before R2 setup: %s", exc)
        abort(503, description="Learning file storage is not connected yet.")
    except Exception:
        current_app.logger.exception("Unable to create signed learning file URL")
        abort(502, description="Learning file could not be opened. Please retry.")
    return redirect(signed_url, code=302)
