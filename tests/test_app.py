from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models import AdminUser, FeeRecord, Student


def make_admin(app):
    with app.app_context():
        admin = AdminUser(username="admin")
        admin.set_password("correct-horse-battery")
        db.session.add(admin)
        db.session.commit()
        return admin.id


def login_admin(client):
    return client.post(
        "/admin/login",
        data={"username": "admin", "password": "correct-horse-battery"},
        follow_redirects=False,
    )


def test_public_pages_and_health_endpoint(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"LEARN. IMPROVE." in response.data
    assert b"Physical Science" in response.data
    assert b"Life Science" in response.data

    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


def test_protected_admin_and_student_routes(client):
    assert client.get("/admin/").status_code == 302
    assert client.get("/student/").status_code == 302


def test_admin_can_create_student_and_month_records(app, client):
    make_admin(app)
    assert login_admin(client).status_code == 302

    form_response = client.get("/admin/students/new")
    assert form_response.status_code == 200
    assert b'value="600.00"' in form_response.data

    response = client.post(
        "/admin/students/new",
        data={
            "student_code": "stu-001",
            "full_name": "Asha Sen",
            "monthly_fee": "500",
            "access_code": "123456",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302

    with app.app_context():
        student = Student.query.filter_by(student_code="STU-001").one()
        assert student.full_name == "Asha Sen"
        assert student.access_code_hash != "123456"
        assert student.check_access_code("123456")
        records = FeeRecord.query.filter_by(
            student_id=student.id, academic_year=date.today().year
        ).all()
        assert len(records) == 12
        assert all(item.status == "not_started" for item in records)


def test_admin_can_record_paid_month(app, client):
    make_admin(app)
    login_admin(client)
    with app.app_context():
        student = Student(
            student_code="STU-002",
            full_name="Riya Das",
            monthly_fee=Decimal("450.00"),
        )
        student.set_access_code("654321")
        db.session.add(student)
        db.session.flush()
        db.session.add(FeeRecord(
            student_id=student.id,
            academic_year=date.today().year,
            month_number=1,
            amount=Decimal("450.00"),
            status="not_started",
        ))
        student_id = student.id
        db.session.commit()

    response = client.post(
        f"/admin/students/{student_id}/fees/{date.today().year}/1",
        data={
            "status": "paid", "amount": "450",
            "paid_on": "2026-01-10", "note": "Cash",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    with app.app_context():
        record = FeeRecord.query.filter_by(
            student_id=student_id, academic_year=date.today().year, month_number=1
        ).one()
        assert record.status == "paid"
        assert record.amount == Decimal("450.00")
        assert record.paid_on == date(2026, 1, 10)


def test_student_sees_only_own_dashboard_and_fee_records(app, client):
    with app.app_context():
        own = Student(
            student_code="STU-010", full_name="Mina Roy",
            monthly_fee=Decimal("300"),
        )
        own.set_access_code("778899")
        other = Student(
            student_code="STU-011", full_name="Other Student",
            monthly_fee=Decimal("300"),
        )
        other.set_access_code("112233")
        db.session.add_all([own, other])
        db.session.flush()
        db.session.add(FeeRecord(
            student_id=own.id, academic_year=date.today().year,
            month_number=1, amount=Decimal("300"), status="paid",
            paid_on=date(2026, 1, 8),
        ))
        db.session.add(FeeRecord(
            student_id=other.id, academic_year=date.today().year,
            month_number=1, amount=Decimal("300"), status="unpaid",
        ))
        db.session.commit()

    response = client.post(
        "/student/login",
        data={"student_code": "STU-010", "access_code": "778899"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Mina Roy" in response.data
    assert b"Other Student" not in response.data
    assert b"PAID" in response.data


def test_wrong_student_access_code_is_rejected(app, client):
    with app.app_context():
        student = Student(
            student_code="STU-099", full_name="Test Student",
            monthly_fee=Decimal("200"),
        )
        student.set_access_code("correct-code")
        db.session.add(student)
        db.session.commit()

    response = client.post(
        "/student/login",
        data={"student_code": "STU-099", "access_code": "wrong-code"},
    )
    assert response.status_code == 200
    assert b"incorrect" in response.data


def test_admin_fee_report_and_dashboard_totals(app, client):
    make_admin(app)
    login_admin(client)
    today = date.today()
    with app.app_context():
        paid_student = Student(
            student_code="STU-201", full_name="Paid Student",
            monthly_fee=Decimal("500.00"),
        )
        paid_student.set_access_code("111222")
        unpaid_student = Student(
            student_code="STU-202", full_name="Unpaid Student",
            monthly_fee=Decimal("300.00"),
        )
        unpaid_student.set_access_code("333444")
        db.session.add_all([paid_student, unpaid_student])
        db.session.flush()
        db.session.add_all([
            FeeRecord(
                student_id=paid_student.id, academic_year=today.year,
                month_number=today.month, amount=Decimal("500.00"),
                paid_amount=Decimal("500.00"), status="paid", paid_on=today,
            ),
            FeeRecord(
                student_id=unpaid_student.id, academic_year=today.year,
                month_number=today.month, amount=Decimal("300.00"),
                status="unpaid",
            ),
        ])
        db.session.commit()

    dashboard_response = client.get("/admin/")
    assert dashboard_response.status_code == 200
    assert b"500.00" in dashboard_response.data
    assert b"300.00" in dashboard_response.data
    assert b"800.00" in dashboard_response.data

    report_response = client.get(
        f"/admin/fees?year={today.year}&month={today.month}&status=unpaid"
    )
    assert report_response.status_code == 200
    assert b"Unpaid Student" in report_response.data
    assert b"Paid Student" not in report_response.data
    assert b"FEE MANAGEMENT" in report_response.data


def test_student_directory_can_filter_inactive_students(app, client):
    make_admin(app)
    login_admin(client)
    with app.app_context():
        active = Student(
            student_code="STU-301", full_name="Active Person",
            monthly_fee=Decimal("250.00"),
        )
        active.set_access_code("111222")
        inactive = Student(
            student_code="STU-302", full_name="Inactive Person",
            monthly_fee=Decimal("350.00"), is_active=False,
        )
        inactive.set_access_code("333444")
        db.session.add_all([active, inactive])
        db.session.commit()

    response = client.get("/admin/students?status=inactive")
    assert response.status_code == 200
    assert b"Inactive Person" in response.data
    assert b"Active Person" not in response.data


def test_monthly_fee_change_preserves_history_and_paid_months(app, client):
    make_admin(app)
    login_admin(client)
    today = date.today()
    with app.app_context():
        student = Student(
            student_code="STU-401", full_name="Fee Change Student",
            monthly_fee=Decimal("500.00"),
        )
        student.set_access_code("123456")
        db.session.add(student)
        db.session.flush()
        past_year = today.year if today.month > 1 else today.year - 1
        past_month = today.month - 1 if today.month > 1 else 12
        past = FeeRecord(
            student_id=student.id, academic_year=past_year,
            month_number=past_month, amount=Decimal("500.00"), status="unpaid",
        )
        current = FeeRecord(
            student_id=student.id, academic_year=today.year,
            month_number=today.month, amount=Decimal("500.00"), status="unpaid",
        )
        paid = FeeRecord(
            student_id=student.id, academic_year=today.year + 1,
            month_number=2, amount=Decimal("500.00"), paid_amount=Decimal("500.00"),
            status="paid", paid_on=today,
        )
        future = FeeRecord(
            student_id=student.id, academic_year=today.year + 1,
            month_number=1, amount=Decimal("500.00"), status="not_started",
        )
        db.session.add_all([past, current, paid, future])
        db.session.commit()
        student_id = student.id
        past_id, current_id, paid_id, future_id = past.id, current.id, paid.id, future.id

    response = client.post(
        f"/admin/students/{student_id}/edit",
        data={
            "full_name": "Fee Change Student",
            "student_code": "STU-401",
            "monthly_fee": "650",
            "access_code": "",
            "is_active": "on",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(FeeRecord, past_id).amount == Decimal("500.00")
        assert db.session.get(FeeRecord, current_id).amount == Decimal("500.00")
        assert db.session.get(FeeRecord, paid_id).amount == Decimal("500.00")
        assert db.session.get(FeeRecord, future_id).amount == Decimal("650.00")


def test_admin_session_can_switch_to_student_and_back(app, client):
    make_admin(app)
    with app.app_context():
        student = Student(
            student_code="05", full_name="Rudra Biswas",
            monthly_fee=Decimal("600.00"),
        )
        student.set_access_code("Rudra05@")
        db.session.add(student)
        db.session.commit()

    assert login_admin(client).status_code == 302

    # An existing admin session must be cleared, not redirected back to admin.
    response = client.get("/student/login")
    assert response.status_code == 200
    assert b"Student" in response.data
    assert b"sign in" in response.data

    response = client.post(
        "/student/login",
        data={"student_code": "05", "access_code": "Rudra05@"}, 
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Rudra Biswas" in response.data

    # The Student Dashboard exposes a working POST sign-out form.
    dashboard = client.get("/student/")
    assert dashboard.status_code == 200
    assert b'action="/logout"' in dashboard.data
    response = client.post("/logout", follow_redirects=False)
    assert response.status_code == 302

    # After sign-out, the admin can sign in again in the same browser.
    response = client.get("/admin/login")
    assert response.status_code == 200
    response = login_admin(client)
    assert response.status_code == 302
    assert client.get("/admin/").status_code == 200


def test_student_session_can_switch_to_admin(app, client):
    make_admin(app)
    with app.app_context():
        student = Student(
            student_code="STU-SWITCH", full_name="Switch Student",
            monthly_fee=Decimal("600.00"),
        )
        student.set_access_code("switch-code")
        db.session.add(student)
        db.session.commit()

    client.post(
        "/student/login",
        data={"student_code": "STU-SWITCH", "access_code": "switch-code"},
    )
    response = client.get("/admin/login")
    assert response.status_code == 200
    assert b"Admin" in response.data
    response = login_admin(client)
    assert response.status_code == 302
    assert client.get("/admin/").status_code == 200


def test_admin_pages_show_mobile_signout_and_navigation_controls(app, client):
    make_admin(app)
    login_admin(client)
    for path in ("/admin/", "/admin/students", "/admin/fees"):
        response = client.get(path)
        assert response.status_code == 200
        assert b"SIGN OUT" in response.data
        assert b'id="openMenu"' in response.data
