"""Public landing page and account-aware learning shortcuts."""
from flask import Blueprint, abort, redirect, render_template, url_for
from flask_login import current_user

main_bp = Blueprint("main", __name__)

PUBLIC_SUBJECTS = {"math", "physical_science", "life_science"}


@main_bp.get("/")
def home():
    return render_template("home.html")


@main_bp.get("/routine")
def routine_entry():
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login_choice"))
    if getattr(current_user, "account_type", None) == "admin":
        return redirect(url_for("admin.routine"))
    if getattr(current_user, "account_type", None) == "student":
        return redirect(url_for("student.class_routine"))
    abort(403)


@main_bp.get("/subjects/<subject>")
def subject_entry(subject):
    if subject not in PUBLIC_SUBJECTS:
        abort(404)
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login_choice"))
    if getattr(current_user, "account_type", None) == "admin":
        return redirect(url_for("admin.library", subject=subject))
    if getattr(current_user, "account_type", None) == "student":
        return redirect(url_for("student.learning_library", subject=subject))
    abort(403)
