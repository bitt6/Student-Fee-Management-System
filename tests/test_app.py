from app import create_app


def test_homepage_loads():
    app = create_app()
    app.config.update(TESTING=True)
    response = app.test_client().get("/")
    assert response.status_code == 200
    assert b"LEARN. IMPROVE." in response.data
    assert b"Physical Science" in response.data
    assert b"Life Science" in response.data


def test_health_endpoint():
    app = create_app()
    app.config.update(TESTING=True)
    response = app.test_client().get("/api/health")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"
