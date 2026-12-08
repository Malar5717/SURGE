import pytest
from fastapi.testclient import TestClient

from app.main import app

PAGE = "<!doctype html><title>SURGE</title><div id=root></div>"


@pytest.fixture
def built_app(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text(PAGE, encoding="utf-8")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "app.js").write_text("console.log('surge')", encoding="utf-8")
    (tmp_path / "sw.js").write_text("self.addEventListener('install', () => {})")
    (tmp_path / "manifest.webmanifest").write_text(
        '{"name": "SURGE"}', encoding="utf-8"
    )
    monkeypatch.setattr("app.main.DIST_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def browser():
    with TestClient(app) as client:
        yield client


def test_root_serves_the_app_page(built_app, browser):
    response = browser.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "SURGE" in response.text


def test_unknown_non_api_path_serves_the_app_page(built_app, browser):
    response = browser.get("/incidents/123")
    assert response.status_code == 200
    assert "SURGE" in response.text


def test_built_files_are_served_directly(built_app, browser):
    response = browser.get("/assets/app.js")
    assert response.status_code == 200
    assert "surge" in response.text


def test_service_worker_is_not_cached(built_app, browser):
    response = browser.get("/sw.js")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"


def test_manifest_has_the_manifest_content_type(built_app, browser):
    response = browser.get("/manifest.webmanifest")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/manifest+json"
    )


def test_unknown_api_path_is_json_not_the_app_page(built_app, browser):
    response = browser.get("/api/no-such-route")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
    assert "SURGE" not in response.text


def test_health_works_under_api(built_app, browser):
    response = browser.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_static_pages_get_the_security_headers(built_app, browser):
    response = browser.get("/")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "same-origin"
    assert (
        response.headers["permissions-policy"]
        == "camera=(self), geolocation=(self)"
    )
