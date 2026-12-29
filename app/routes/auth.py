"""Administrator and student sign-in."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_user, logout_user

from ..extensions import limiter
from ..models import AdminUser, Student

auth_bp = Blueprint("auth", __name__)


@auth_bp.get("/login")
def login_choice():
    if current_user.is_authenticated:
        return redirect(url_for("admin.dashboard") if current_user.account_type == "admin" else url_for("student.dashboard"))
    return render_template("auth/login_choice.html")


@auth_bp.route("/admin/login", methods=["GET", "POST"])
@limiter.limit("5 per 15 minutes")
def admin_login():
    if current_user.is_authenticated:
        return redirect(url_for("admin.dashboard") if current_user.account_type == "admin" else url_for("student.dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        admin = AdminUser.query.filter_by(username=username, is_active=True).first()
        if admin and admin.check_password(password):
            login_user(admin, remember=False, fresh=True)
            return redirect(url_for("admin.dashboard"))
        flash("The username or password is incorrect.", "error")
    return render_template("auth/admin_login.html")


@auth_bp.route("/student/login", methods=["GET", "POST"])
@limiter.limit("5 per 15 minutes")
def student_login():
    if current_user.is_authenticated:
        return redirect(url_for("admin.dashboard") if current_user.account_type == "admin" else url_for("student.dashboard"))
    if request.method == "POST":
        student_code = request.form.get("student_code", "").strip().upper()
        access_code = request.form.get("access_code", "")
        student = Student.query.filter_by(student_code=student_code, is_active=True).first()
        if student and student.check_access_code(access_code):
            login_user(student, remember=False, fresh=True)
            return redirect(url_for("student.dashboard"))
        flash("The Student ID or Access Code is incorrect.", "error")
    return render_template("auth/student_login.html")


@auth_bp.post("/logout")
def logout():
    logout_user()
    flash("You have been signed out.", "success")
    return redirect(url_for("auth.login_choice"))
