"""Student self-service dashboard. A student can only access their own session record."""
from datetime import date
from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..models import FeeRecord, LearningResource, LearningTopic, Notice, RoutineSlot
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
        notices=Notice.query.filter_by(is_published=True).order_by(Notice.created_at.desc(), Notice.id.desc()).limit(10).all(),
    )


@student_bp.get("/routine")
def class_routine():
    # Public read-only view. Only editing the timetable is admin-protected.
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
    if subject_filter not in LIBRARY_SUBJECTS:
        subject_filter = "all"
    if type_filter not in LIBRARY_TYPES and type_filter != "all":
        type_filter = "all"

    topic_query = LearningTopic.query.filter_by(is_published=True)
    if subject_filter in LIBRARY_SUBJECTS:
        topic_query = topic_query.filter_by(subject=subject_filter)
    topics = topic_query.order_by(
        LearningTopic.subject.asc(), LearningTopic.sort_order.asc(),
        LearningTopic.title.asc(),
    ).all()

    topic_counts = {}
    counts = {key: 0 for key in LIBRARY_TYPES}
    for topic in topics:
        topic_counts[topic.id] = {}
        for key in LIBRARY_TYPES:
            count = LearningResource.query.filter_by(
                topic_id=topic.id, is_published=True, resource_type=key
            ).count()
            topic_counts[topic.id][key] = count
            counts[key] += count

    # A selected category should show only chapters that contain that category.
    if type_filter in LIBRARY_TYPES:
        topics = [topic for topic in topics if topic_counts[topic.id][type_filter] > 0]

    # Keep older resources uploaded before topics were introduced accessible.
    legacy_query = LearningResource.query.filter_by(is_published=True, topic_id=None)
    if subject_filter in LIBRARY_SUBJECTS:
        legacy_query = legacy_query.filter_by(subject=subject_filter)
    if type_filter in LIBRARY_TYPES:
        legacy_query = legacy_query.filter_by(resource_type=type_filter)
    legacy_resources = legacy_query.order_by(LearningResource.created_at.desc()).all()

    return render_template(
        "student/library.html",
        topics=topics,
        topic_counts=topic_counts,
        legacy_resources=legacy_resources,
        subject_filter=subject_filter,
        type_filter=type_filter,
        subjects=LIBRARY_SUBJECTS,
        resource_types=LIBRARY_TYPES,
        counts=counts,
        has_any_topics=LearningTopic.query.filter_by(is_published=True).count() > 0,
    )


@student_bp.get("/library/topic/<int:topic_id>")
@login_required
def learning_topic_detail(topic_id):
    if getattr(current_user, "account_type", None) != "student":
        abort(403)
    topic = LearningTopic.query.filter_by(id=topic_id, is_published=True).first_or_404()
    type_filter = request.args.get("type", "all").strip()
    if type_filter not in LIBRARY_TYPES and type_filter != "all":
        type_filter = "all"

    counts = {
        key: LearningResource.query.filter_by(
            topic_id=topic.id, is_published=True, resource_type=key
        ).count()
        for key in LIBRARY_TYPES
    }
    query = LearningResource.query.filter_by(topic_id=topic.id, is_published=True)
    if type_filter in LIBRARY_TYPES:
        query = query.filter_by(resource_type=type_filter)
    resources = query.order_by(LearningResource.created_at.asc()).all()

    return render_template(
        "student/topic_detail.html",
        topic=topic,
        resources=resources,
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
