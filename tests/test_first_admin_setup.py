from app.extensions import db
from app.models import AdminUser


def test_first_admin_setup_creates_account_and_closes_it(app, client, monkeypatch):
    secret = "test-only-one-time-setup-secret"
    monkeypatch.setenv("INITIAL_ADMIN_SETUP_TOKEN", secret)

    page = client.get("/admin/setup")
    assert page.status_code == 200
    assert secret.encode() not in page.data
    assert page.headers["Cache-Control"].startswith("no-store")

    denied = client.post("/admin/setup", data={
        "setup_token": "wrong-key",
        "username": "owner",
        "password": "correct-horse-battery-12",
        "confirm_password": "correct-horse-battery-12",
    })
    assert denied.status_code == 403

    created = client.post("/admin/setup", data={
        "setup_token": secret,
        "username": "owner",
        "password": "correct-horse-battery-12",
        "confirm_password": "correct-horse-battery-12",
    })
    assert created.status_code == 302
    assert created.headers["Location"].endswith("/admin/")

    with app.app_context():
        admin = AdminUser.query.filter_by(username="owner").one()
        assert admin.check_password("correct-horse-battery-12")
        assert admin.password_hash != "correct-horse-battery-12"

    assert client.get("/admin/setup").status_code == 404


def test_first_admin_setup_requires_secret_and_no_existing_admin(app, client, monkeypatch):
    monkeypatch.delenv("INITIAL_ADMIN_SETUP_TOKEN", raising=False)
    assert client.get("/admin/setup").status_code == 404

    monkeypatch.setenv("INITIAL_ADMIN_SETUP_TOKEN", "test-only-one-time-setup-secret")
    with app.app_context():
        admin = AdminUser(username="already-created")
        admin.set_password("existing-password")
        db.session.add(admin)
        db.session.commit()

    assert client.get("/admin/setup").status_code == 404


def test_first_admin_setup_validates_password(app, client, monkeypatch):
    secret = "test-only-one-time-setup-secret"
    monkeypatch.setenv("INITIAL_ADMIN_SETUP_TOKEN", secret)

    response = client.post("/admin/setup", data={
        "setup_token": secret,
        "username": "owner",
        "password": "too-short",
        "confirm_password": "too-short",
    })
    assert response.status_code == 200
    assert b"at least 12 characters" in response.data

    with app.app_context():
        assert AdminUser.query.count() == 0
