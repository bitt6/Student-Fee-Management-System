"""Flask application factory and CLI setup."""
import click
from flask import Flask, flash, redirect, request, url_for
from flask_wtf.csrf import CSRFError

from config import Config
from .extensions import csrf, db, limiter, login_manager, migrate


def create_app(config_class=Config):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class)

    if (
        not app.testing
        and not app.debug
        and app.config["SECRET_KEY"] == "local-development-only-change-me"
    ):
        raise RuntimeError("Set a strong SECRET_KEY before running outside debug mode.")

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    login_manager.login_view = "auth.login_choice"
    login_manager.login_message = "Please sign in to continue."
    login_manager.login_message_category = "warning"

    from . import models  # noqa: F401
    from .models import AdminUser, Student
    from .routes.main import main_bp
    from .routes.auth import auth_bp
    from .routes.admin import admin_bp
    from .routes.student import student_bp
    from .routes.api import api_bp

    @login_manager.user_loader
    def load_user(user_id):
        try:
            account_type, raw_id = user_id.split(":", 1)
            record_id = int(raw_id)
        except (AttributeError, ValueError):
            return None
        if account_type == "admin":
            return db.session.get(AdminUser, record_id)
        if account_type == "student":
            return db.session.get(Student, record_id)
        return None

    @login_manager.unauthorized_handler
    def unauthorized():
        return redirect(url_for("auth.login_choice"))

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        flash("Your form session expired. Please try again.", "warning")
        return redirect(request.referrer or url_for("auth.login_choice"))

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(student_bp, url_prefix="/student")
    app.register_blueprint(api_bp, url_prefix="/api")

    @app.cli.command("create-admin")
    def create_admin():
        """Create an administrator with a hidden terminal password prompt."""
        username = click.prompt("Admin username").strip()
        if not username:
            raise click.ClickException("Username cannot be empty.")
        if AdminUser.query.filter_by(username=username).first():
            raise click.ClickException("That admin username already exists.")
        password = click.prompt("Admin password", hide_input=True, confirmation_prompt=True)
        if len(password) < 10:
            raise click.ClickException("Use a password with at least 10 characters.")
        admin = AdminUser(username=username)
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()
        click.echo(f"Administrator '{username}' created.")

    return app
