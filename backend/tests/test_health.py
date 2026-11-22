from fastapi.testclient import TestClient

from app.main import app


def test_health_ok_and_leaks_no_secrets():
    body = TestClient(app).get("/health").json()
    assert body["status"] == "ok"
    assert "gemini_api_key" not in body
