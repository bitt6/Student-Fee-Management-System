"""Student self-service dashboard. A student can only access their own session record."""
from datetime import date
from flask import Blueprint, abort, render_template
from flask_login import current_user, login_required

from ..models import FeeRecord

student_bp = Blueprint("student", __name__)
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
    )
