"""Administrator and student sign-in plus one-time first-admin setup."""
import hashlib
import hmac
import os
from threading import Lock

from flask import Blueprint, abort, flash, make_response, redirect, render_template, request, url_for
from flask_login import current_user, login_user, logout_user

from ..extensions import client_ip_for_rate_limit, db, limiter
from ..models import AdminUser, Student

auth_bp = Blueprint("auth", __name__)
_admin_setup_lock = Lock()


def login_rate_limit_key():
    """Return a privacy-preserving key for the account being authenticated."""
    if request.path.endswith("/student/login"):
        account_type = "student"
        identity = request.form.get("student_code", "").strip().upper()
    else:
        account_type = "admin"
        identity = request.form.get("username", "").strip().casefold()

    if not identity:
        identity = f"missing:{client_ip_for_rate_limit()}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return f"{account_type}:{digest}"


@auth_bp.errorhandler(429)
def handle_auth_rate_limit(_error):
    """Keep the login UI usable when a sign-in attempt limit is reached."""
    flash("Too many login attempts. Please wait a little before trying again.", "warning")
    if request.path.endswith("/student/login"):
        endpoint = "auth.student_login"
    elif request.path.endswith("/admin/login"):
        endpoint = "auth.admin_login"
    elif request.path.endswith("/admin/setup"):
        endpoint = "auth.first_admin_setup"
    else:
        endpoint = "auth.login_choice"
    return redirect(url_for(endpoint), code=303)


@auth_bp.get("/login")
def login_choice():
    if current_user.is_authenticated:
        return redirect(url_for("admin.dashboard") if current_user.account_type == "admin" else url_for("student.dashboard"))
    return render_template("auth/login_choice.html")


@auth_bp.route("/admin/setup", methods=["GET", "POST"])
@limiter.limit("5 per hour")
def first_admin_setup():
    """Create the first admin only, using a one-time secret supplied outside the app."""
    setup_secret = os.getenv("INITIAL_ADMIN_SETUP_TOKEN", "")
    if not setup_secret or AdminUser.query.first():
        abort(404)

    if request.method == "POST":
        supplied_secret = request.form.get("setup_token", "")
        if not hmac.compare_digest(setup_secret, supplied_secret):
            abort(403)

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirmation = request.form.get("confirm_password", "")

        if not username or len(username) > 60:
            flash("Enter a username using 1–60 characters.", "error")
        elif len(password) < 12:
            flash("Use a password with at least 12 characters.", "error")
        elif password != confirmation:
            flash("The passwords do not match.", "error")
        else:
            # Serialize setup attempts within this web worker, then re-check the
            # database before inserting. Production currently runs one replica.
            with _admin_setup_lock:
                if AdminUser.query.first():
                    abort(404)
                admin = AdminUser(username=username)
                admin.set_password(password)
                db.session.add(admin)
                try:
                    db.session.commit()
                except Exception:
                    db.session.rollback()
                    flash("The administrator could not be created. Check the username and try again.", "error")
                else:
                    # The database now permanently closes this endpoint.
                    os.environ.pop("INITIAL_ADMIN_SETUP_TOKEN", None)
                    login_user(admin, remember=False, fresh=True)
                    flash("Your administrator account is ready.", "success")
                    return redirect(url_for("admin.dashboard"))

    response = make_response(render_template("auth/first_admin_setup.html"))
    response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@auth_bp.route("/admin/login", methods=["GET", "POST"])
@limiter.limit("100 per 15 minutes", key_func=client_ip_for_rate_limit, methods=["POST"])
@limiter.limit("10 per 15 minutes", key_func=login_rate_limit_key, methods=["POST"])
def admin_login():
    if current_user.is_authenticated:
        if current_user.account_type == "admin":
            return redirect(url_for("admin.dashboard"))
        # Switch cleanly when an already signed-in student opens Admin Login.
        logout_user()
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
@limiter.limit("100 per 15 minutes", key_func=client_ip_for_rate_limit, methods=["POST"])
@limiter.limit("10 per 15 minutes", key_func=login_rate_limit_key, methods=["POST"])
def student_login():
    if current_user.is_authenticated:
        if current_user.account_type == "student":
            return redirect(url_for("student.dashboard"))
        # An admin session must not hijack the Student Login page.
        logout_user()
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
