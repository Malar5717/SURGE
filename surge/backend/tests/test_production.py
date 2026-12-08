from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import AuthEvent


def _signup(client, handle, headers=None):
    return client.post(
        "/api/auth/signup",
        json={"handle": handle, "password": "password123"},
        headers=headers or {},
    )


def test_security_headers_are_present_on_api_and_error_responses(client):
    for response in (client.get("/api/health"), client.get("/no-such-page")):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "same-origin"
        assert (
            response.headers["permissions-policy"]
            == "camera=(self), geolocation=(self)"
        )


def test_docs_are_off_when_disabled(monkeypatch):
    monkeypatch.setattr("app.main.DOCS_ENABLED", False)
    with TestClient(app) as root_client:
        assert root_client.get("/docs").status_code == 404
        assert root_client.get("/openapi.json").status_code == 404
        assert root_client.get("/redoc").status_code == 404


def test_docs_are_on_when_enabled(monkeypatch):
    monkeypatch.setattr("app.main.DOCS_ENABLED", True)
    with TestClient(app) as root_client:
        assert root_client.get("/docs").status_code == 200
        assert root_client.get("/openapi.json").status_code == 200


def test_forwarded_address_is_used_when_trusted(client, session, monkeypatch):
    monkeypatch.setattr("app.auth.TRUST_PROXY_HEADERS", True)
    response = _signup(
        client, "asha", {"x-forwarded-for": "203.0.113.5, 10.0.0.1"}
    )
    assert response.status_code == 201

    event = session.scalar(select(AuthEvent))
    assert event.ip == "203.0.113.5"


def test_forwarded_address_is_ignored_when_not_trusted(
    client, session, monkeypatch
):
    monkeypatch.setattr("app.auth.TRUST_PROXY_HEADERS", False)
    response = _signup(client, "asha", {"x-forwarded-for": "203.0.113.5"})
    assert response.status_code == 201

    event = session.scalar(select(AuthEvent))
    assert event.ip == "testclient"


def test_rate_limit_uses_the_forwarded_address_when_trusted(client, monkeypatch):
    monkeypatch.setattr("app.auth.TRUST_PROXY_HEADERS", True)
    first = {"x-forwarded-for": "198.51.100.7"}
    second = {"x-forwarded-for": "198.51.100.8"}

    for i in range(5):
        assert _signup(client, f"user{i}", first).status_code == 201

    assert _signup(client, "other", second).status_code == 201
    assert _signup(client, "blocked", first).status_code == 429


def test_secure_cookie_flag_follows_the_setting(client, monkeypatch):
    monkeypatch.setenv("COOKIE_SECURE", "true")
    response = _signup(client, "asha")
    assert "secure" in response.headers["set-cookie"].lower()

    client.cookies.clear()
    monkeypatch.setenv("COOKIE_SECURE", "false")
    response = _signup(client, "ravi")
    assert "secure" not in response.headers["set-cookie"].lower()
