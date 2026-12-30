from datetime import date
from decimal import Decimal

from app.extensions import client_ip_for_rate_limit, db
from app.routes.auth import login_rate_limit_key
from app.models import AdminUser, FeeRecord, LearningResource, LearningTopic, RoutineSlot, Student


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


def test_rate_limit_uses_valid_railway_client_ip(app):
    with app.test_request_context("/", headers={"X-Real-IP": "203.0.113.25"}):
        assert client_ip_for_rate_limit() == "203.0.113.25"


def test_rate_limit_falls_back_for_invalid_railway_client_ip(app):
    with app.test_request_context(
        "/", headers={"X-Real-IP": "not-an-ip"},
        environ_base={"REMOTE_ADDR": "192.0.2.15"},
    ):
        assert client_ip_for_rate_limit() == "192.0.2.15"


def test_hsts_is_set_when_secure_sessions_are_enabled(app, client):
    app.config["SESSION_COOKIE_SECURE"] = True
    response = client.get("/")
    assert response.headers.get("Strict-Transport-Security") == "max-age=31536000"


def test_public_pages_and_health_endpoint(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"LEARN. IMPROVE." in response.data
    assert b"languageToggle" not in response.data
    assert b"Physical Science" in response.data
    assert b"Life Science" in response.data
    assert b"CLASS ROUTINE" in response.data
    assert b"/subjects/math" in response.data
    assert b'href="/routine"' in response.data
    assert b"weekly class routine is open to everyone" in response.data.lower()
    script = client.get("/static/js/main.js")
    assert script.status_code == 200
    assert b"[data-reveal]" in script.data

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


def test_learning_library_is_separate_for_admin_and_student(app, client, monkeypatch):
    make_admin(app)
    login_admin(client)

    # A missing cloud configuration must not break the admin page.
    monkeypatch.setattr("app.routes.admin.r2_is_configured", lambda: False)
    page = client.get("/admin/library")
    assert page.status_code == 200
    assert b"Learning Library" in page.data
    assert b"Cloud storage is not connected yet" in page.data

    created_topic = client.post(
        "/admin/library/topics",
        data={
            "subject": "physical_science",
            "title": "Newton's Laws",
            "description": "Class 10 motion and force",
        },
        follow_redirects=False,
    )
    assert created_topic.status_code == 302
    with app.app_context():
        topic_id = LearningTopic.query.filter_by(title="Newton's Laws").one().id

    class FakeR2:
        def generate_presigned_url(self, operation, Params, ExpiresIn):
            if operation == "put_object":
                return "https://storage.example.test/upload"
            return "https://storage.example.test/private-file"

        def head_object(self, Bucket, Key):
            return {"ContentLength": 1024, "ContentType": "application/pdf"}

        def delete_object(self, Bucket, Key):
            return {}

    fake_r2 = FakeR2()
    monkeypatch.setattr("app.routes.admin.get_r2_client", lambda: fake_r2)
    monkeypatch.setattr("app.routes.admin.get_r2_bucket", lambda: "private-learning-bucket")

    prepared = client.post(
        "/admin/library/upload-url",
        json={
            "filename": "newton-laws.pdf",
            "file_size": 1024,
            "subject": "physical_science",
            "topic_id": topic_id,
            "resource_type": "pdf",
        },
    )
    assert prepared.status_code == 200
    upload_data = prepared.get_json()
    assert upload_data["upload_url"].startswith("https://storage.example.test/")
    assert upload_data["headers"]["Content-Type"] == "application/pdf"

    saved = client.post(
        "/admin/library",
        data={
            "title": "Newton's Laws",
            "description": "Class 10 Physical Science chapter notes.",
            "subject": "physical_science",
            "topic_id": topic_id,
            "resource_type": "pdf",
            "original_filename": "newton-laws.pdf",
            "object_key": upload_data["object_key"],
        },
        follow_redirects=False,
    )
    assert saved.status_code == 302

    with app.app_context():
        resource = LearningResource.query.filter_by(title="Newton's Laws").one()
        resource_id = resource.id
        student = Student(
            student_code="LIB-05", full_name="Library Test Student",
            monthly_fee=Decimal("600.00"),
        )
        student.set_access_code("library-access")
        db.session.add(student)
        db.session.commit()

    # Switching from the active admin session to Student Login is supported.
    response = client.get("/student/login")
    assert response.status_code == 200
    response = client.post(
        "/student/login",
        data={"student_code": "LIB-05", "access_code": "library-access"},
        follow_redirects=False,
    )
    assert response.status_code == 302

    library_page = client.get("/student/library?subject=physical_science")
    assert library_page.status_code == 200
    assert b"Newton&#39;s Laws" in library_page.data or b"Newton's Laws" in library_page.data
    assert b"Physical Science" in library_page.data
    assert b"Newton&#39;s Laws" in library_page.data or b"Newton's Laws" in library_page.data
    topic_page = client.get(f"/student/library/topic/{topic_id}")
    assert topic_page.status_code == 200
    assert b"PDFs" in topic_page.data
    assert b"Newton&#39;s Laws" in topic_page.data or b"Newton's Laws" in topic_page.data

    # Private file URLs are minted only after the signed-in student requests a resource.
    monkeypatch.setattr("app.routes.student.get_r2_client", lambda: fake_r2)
    monkeypatch.setattr("app.routes.student.get_r2_bucket", lambda: "private-learning-bucket")
    file_response = client.get(f"/student/library/{resource_id}/file")
    assert file_response.status_code == 302
    assert file_response.headers["Location"] == "https://storage.example.test/private-file"

    # A student cannot enter the admin uploader or delete resources.
    assert client.get("/admin/library").status_code == 403


def test_learning_library_rejects_unsupported_file_types(app, client):
    make_admin(app)
    login_admin(client)
    topic_response = client.post(
        "/admin/library/topics",
        data={"subject": "math", "title": "Algebra"},
    )
    assert topic_response.status_code == 302
    with app.app_context():
        topic_id = LearningTopic.query.filter_by(title="Algebra").one().id
    response = client.post(
        "/admin/library/upload-url",
        json={
            "filename": "not-a-pdf.docx",
            "file_size": 2048,
            "subject": "math",
            "topic_id": topic_id,
            "resource_type": "suggestion",
        },
    )
    assert response.status_code == 400
    assert b"PDF files" in response.data



def test_admin_can_publish_weekly_routine_and_student_can_view_it(app, client):
    make_admin(app)
    assert login_admin(client).status_code == 302

    response = client.get("/admin/routine")
    assert response.status_code == 200
    assert b"Monday" in response.data and b"Sunday" in response.data
    assert b"start_period_0_math" in response.data and b">AM</option>" in response.data

    saved = client.post(
        "/admin/routine",
        data={
            "subjects_0": ["math", "physical_science"],
            "start_hour_0_math": "04", "start_minute_0_math": "00", "start_period_0_math": "PM",
            "end_hour_0_math": "05", "end_minute_0_math": "00", "end_period_0_math": "PM",
            "start_hour_0_physical_science": "05", "start_minute_0_physical_science": "15", "start_period_0_physical_science": "PM",
            "end_hour_0_physical_science": "06", "end_minute_0_physical_science": "15", "end_period_0_physical_science": "PM",
            "subjects_3": ["life_science"],
            "start_hour_3_life_science": "06", "start_minute_3_life_science": "30", "start_period_3_life_science": "PM",
            "end_hour_3_life_science": "07", "end_minute_3_life_science": "15", "end_period_3_life_science": "PM",
        },
        follow_redirects=False,
    )
    assert saved.status_code == 302
    assert saved.headers["Location"].endswith("/admin/routine")

    with app.app_context():
        assert RoutineSlot.query.count() == 3
        student = Student(
            student_code="ROUTINE-01", full_name="Routine Student",
            monthly_fee=Decimal("600.00"),
        )
        student.set_access_code("routine-pass")
        db.session.add(student)
        db.session.commit()

    client.post(
        "/student/login",
        data={"student_code": "ROUTINE-01", "access_code": "routine-pass"},
        follow_redirects=False,
    )
    dashboard = client.get("/student/")
    assert dashboard.status_code == 200
    assert b"Ready for your next lesson?" not in dashboard.data
    assert b"YOUR WEEK AT A GLANCE" not in dashboard.data
    assert b"Class routine" not in dashboard.data
    assert b"Notice board" not in dashboard.data
    assert b"Payment progress" in dashboard.data
    assert b"Payment history" in dashboard.data

    routine_page = client.get("/student/routine")
    assert routine_page.status_code == 200
    assert b"Monday" in routine_page.data
    assert b"Thursday" in routine_page.data
    assert b"Life Science" in routine_page.data
    assert b"7:15 PM" in routine_page.data
    assert client.get("/admin/routine").status_code == 403


def test_admin_routine_rejects_invalid_times_without_overwriting_existing(app, client):
    make_admin(app)
    login_admin(client)
    original = client.post(
        "/admin/routine",
        data={
            "subjects_0": ["math"],
            "start_hour_0_math": "04", "start_minute_0_math": "00", "start_period_0_math": "PM",
            "end_hour_0_math": "05", "end_minute_0_math": "00", "end_period_0_math": "PM",
        },
    )
    assert original.status_code == 302
    with app.app_context():
        original_count = RoutineSlot.query.count()

    invalid = client.post(
        "/admin/routine",
        data={
            "subjects_1": ["math"],
            "start_hour_1_math": "06", "start_minute_1_math": "00", "start_period_1_math": "PM",
            "end_hour_1_math": "05", "end_minute_1_math": "00", "end_period_1_math": "PM",
        },
        follow_redirects=False,
    )
    assert invalid.status_code == 200
    assert b"End time must be later" in invalid.data
    with app.app_context():
        assert RoutineSlot.query.count() == original_count
        assert RoutineSlot.query.filter_by(weekday=0, subject="math").count() == 1


def test_class_routine_is_public_without_login(client):
    response = client.get("/routine", follow_redirects=True)
    assert response.status_code == 200
    assert b"OPEN TO EVERYONE" in response.data
    assert b"See the days, subjects and class timings without signing in." in response.data
    assert b"SIGN OUT" not in response.data
    assert b"ADMIN LOGIN" not in response.data
    assert b"STUDENT LOGIN" not in response.data


def test_subject_library_shows_only_selected_subject_and_three_large_categories(app, client):
    with app.app_context():
        student = Student(
            student_code="SUBJECT-01", full_name="Subject Test",
            monthly_fee=Decimal("600.00"),
        )
        student.set_access_code("subject-pass")
        db.session.add(student)
        db.session.commit()

    client.post(
        "/student/login",
        data={"student_code": "SUBJECT-01", "access_code": "subject-pass"},
        follow_redirects=False,
    )
    response = client.get("/student/library?subject=math")
    assert response.status_code == 200
    assert b"Math" in response.data
    assert b"Lectures" in response.data
    assert b"PDFs" in response.data
    assert b"Suggestions" in response.data
    assert b"Physical Science" not in response.data
    assert b"Life Science" not in response.data
    assert b"ALL TOPICS" not in response.data
    assert b"material-category-card" in response.data


def test_login_rate_limit_key_is_scoped_to_student_account(app):
    with app.test_request_context(
        "/student/login", method="POST",
        data={"student_code": "STU-100", "access_code": "wrong"},
    ):
        first = login_rate_limit_key()
    with app.test_request_context(
        "/student/login", method="POST",
        data={"student_code": "stu-100", "access_code": "another-wrong"},
    ):
        same_account = login_rate_limit_key()
    with app.test_request_context(
        "/student/login", method="POST",
        data={"student_code": "STU-101", "access_code": "wrong"},
    ):
        another_account = login_rate_limit_key()

    assert first == same_account
    assert first != another_account


def test_login_rate_limit_key_is_separate_for_admin_accounts(app):
    with app.test_request_context(
        "/admin/login", method="POST",
        data={"username": "Teacher", "password": "wrong"},
    ):
        first = login_rate_limit_key()
    with app.test_request_context(
        "/admin/login", method="POST",
        data={"username": "teacher", "password": "another-wrong"},
    ):
        same_account = login_rate_limit_key()

    assert first == same_account
    assert first.startswith("admin:")


def test_home_shows_floating_whatsapp_control_without_fake_destination(app, client):
    app.config["WHATSAPP_NUMBER"] = ""
    response = client.get("/")
    assert response.status_code == 200
    assert b"whatsapp-float" in response.data
    assert b"Contact Teacher" in response.data
    assert b"is-unconfigured" in response.data
    assert b"wa.me/" not in response.data


def test_home_links_whatsapp_button_to_configured_teacher_number(app, client):
    app.config["WHATSAPP_NUMBER"] = "919876543210"
    response = client.get("/")
    assert response.status_code == 200
    assert b'href="https://wa.me/919876543210?text=' in response.data
    assert b"Contact Teacher" in response.data
