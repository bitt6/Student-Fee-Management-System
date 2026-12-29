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
        assert all(item.amount == Decimal("500.00") for item in records)
        assert all(item.paid_amount == Decimal("0.00") for item in records)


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
            paid_amount=Decimal("0.00"),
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
        assert record.paid_amount == Decimal("450.00")
        assert record.paid_on == date(2026, 1, 10)


def test_admin_can_record_partial_payment(app, client):
    make_admin(app)
    login_admin(client)
    with app.app_context():
        student = Student(
            student_code="STU-003",
            full_name="Tara Sen",
            monthly_fee=Decimal("650.00"),
        )
        student.set_access_code("123456")
        db.session.add(student)
        db.session.flush()
        db.session.add(FeeRecord(
            student_id=student.id,
            academic_year=date.today().year,
            month_number=2,
            amount=Decimal("650.00"),
            paid_amount=Decimal("0.00"),
            status="unpaid",
        ))
        student_id = student.id
        db.session.commit()

    response = client.post(
        f"/admin/students/{student_id}/fees/{date.today().year}/2",
        data={
            "status": "unpaid",
            "amount_due": "650",
            "paid_amount": "250",
            "paid_on": "2026-02-10",
            "note": "First instalment",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302

    with app.app_context():
        record = FeeRecord.query.filter_by(
            student_id=student_id, academic_year=date.today().year, month_number=2
        ).one()
        assert record.amount == Decimal("650.00")
        assert record.paid_amount == Decimal("250.00")
        assert record.balance_amount == Decimal("400.00")
        assert record.display_status == "partial"


def test_overpayment_is_rejected(app, client):
    make_admin(app)
    login_admin(client)
    with app.app_context():
        student = Student(
            student_code="STU-004",
            full_name="Nila Das",
            monthly_fee=Decimal("300.00"),
        )
        student.set_access_code("123456")
        db.session.add(student)
        db.session.flush()
        db.session.add(FeeRecord(
            student_id=student.id,
            academic_year=date.today().year,
            month_number=3,
            amount=Decimal("300.00"),
            paid_amount=Decimal("0.00"),
            status="unpaid",
        ))
        student_id = student.id
        db.session.commit()

    response = client.post(
        f"/admin/students/{student_id}/fees/{date.today().year}/3",
        data={
            "status": "unpaid", "amount_due": "300",
            "paid_amount": "350", "paid_on": "2026-03-10",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    with app.app_context():
        record = FeeRecord.query.filter_by(
            student_id=student_id, academic_year=date.today().year, month_number=3
        ).one()
        assert record.paid_amount == Decimal("0.00")


def test_monthly_fee_change_preserves_current_and_historical_records(app, client):
    make_admin(app)
    login_admin(client)
    today = date.today()
    previous_year, previous_month = (
        (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    )
    future_year = today.year + 1

    with app.app_context():
        student = Student(
            student_code="STU-005",
            full_name="Maya Roy",
            monthly_fee=Decimal("500.00"),
        )
        student.set_access_code("123456")
        db.session.add(student)
        db.session.flush()
        student_id = student.id
        db.session.add_all([
            FeeRecord(
                student_id=student_id, academic_year=previous_year,
                month_number=previous_month, amount=Decimal("500.00"),
                paid_amount=Decimal("0.00"), status="unpaid",
            ),
            FeeRecord(
                student_id=student_id, academic_year=today.year,
                month_number=today.month, amount=Decimal("500.00"),
                paid_amount=Decimal("0.00"), status="not_started",
            ),
            FeeRecord(
                student_id=student_id, academic_year=future_year,
                month_number=1, amount=Decimal("500.00"),
                paid_amount=Decimal("0.00"), status="not_started",
            ),
        ])
        db.session.commit()

    response = client.post(
        f"/admin/students/{student_id}/edit",
        data={
            "full_name": "Maya Roy",
            "student_code": "STU-005",
            "monthly_fee": "700",
            "access_code": "",
            "is_active": "on",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302

    with app.app_context():
        assert db.session.get(Student, student_id).monthly_fee == Decimal("700.00")
        old_record = FeeRecord.query.filter_by(
            student_id=student_id, academic_year=previous_year,
            month_number=previous_month,
        ).one()
        current_record = FeeRecord.query.filter_by(
            student_id=student_id, academic_year=today.year,
            month_number=today.month,
        ).one()
        future_record = FeeRecord.query.filter_by(
            student_id=student_id, academic_year=future_year, month_number=1,
        ).one()
        assert old_record.amount == Decimal("500.00")
        assert current_record.amount == Decimal("500.00")
        assert future_record.amount == Decimal("700.00")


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
            month_number=1, amount=Decimal("300"),
            paid_amount=Decimal("100"), status="unpaid",
            paid_on=date(2026, 1, 8),
        ))
        db.session.add(FeeRecord(
            student_id=other.id, academic_year=date.today().year,
            month_number=1, amount=Decimal("300"),
            paid_amount=Decimal("0"), status="unpaid",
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
    assert b"PARTIAL" in response.data
    assert b"Paid " in response.data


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
