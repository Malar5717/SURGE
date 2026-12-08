import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.main import app
from app.models import ContentReport, Incident, ModerationLog, User


@pytest.fixture
def reporter_client():
    """A separate client logged in as another ordinary user."""
    with TestClient(app) as client:
        response = client.post(
            "/api/auth/signup", json={"handle": "reporter", "password": "password123"}
        )
        assert response.status_code == 201
        yield client


def _incident_id(session, handle="tester"):
    user = session.scalar(select(User).where(User.handle_lower == handle))
    return user.id


def _report(client, target_type, target_id, **extra):
    body = {"target_type": target_type, "target_id": target_id, "reason": "spam"}
    body.update(extra)
    return client.post("/api/reports", json=body)


def test_a_report_is_stored(auth_client, reporter_client, post_incident, session):
    incident = post_incident(auth_client).json()

    response = _report(
        reporter_client, "incident", incident["id"], detail="  please check  "
    )
    assert response.status_code == 201
    body = response.json()
    assert body["reason"] == "spam"
    assert body["detail"] == "please check"
    assert body["status"] == "open"

    stored = session.scalar(select(ContentReport))
    assert stored.target_id == incident["id"]


def test_reporting_your_own_content_gives_422(auth_client, post_incident):
    incident = post_incident(auth_client).json()
    assert _report(auth_client, "incident", incident["id"]).status_code == 422


def test_reporting_the_same_target_twice_gives_409(
    auth_client, reporter_client, post_incident
):
    incident = post_incident(auth_client).json()
    assert _report(reporter_client, "incident", incident["id"]).status_code == 201
    assert _report(reporter_client, "incident", incident["id"]).status_code == 409


def test_reporting_hidden_content_gives_409(
    auth_client, reporter_client, owner_client, post_incident
):
    incident = post_incident(auth_client).json()
    hide = owner_client.post(
        "/api/mod/hide",
        json={
            "target_type": "incident",
            "target_id": incident["id"],
            "reason": "spam",
        },
    )
    assert hide.status_code == 200
    assert _report(reporter_client, "incident", incident["id"]).status_code == 409


def test_over_long_report_detail_gives_422(
    auth_client, reporter_client, post_incident
):
    incident = post_incident(auth_client).json()
    response = _report(
        reporter_client, "incident", incident["id"], detail="x" * 281
    )
    assert response.status_code == 422


def test_eleventh_report_in_an_hour_gives_429(
    auth_client, reporter_client, session
):
    author_id = _incident_id(session)
    targets = []
    for number in range(11):
        incident = Incident(
            category="pothole", lat=13.0, lng=80.0, created_by=author_id
        )
        session.add(incident)
        session.flush()
        targets.append(incident.id)
    session.commit()

    for target_id in targets[:10]:
        assert _report(reporter_client, "incident", target_id).status_code == 201
    assert _report(reporter_client, "incident", targets[10]).status_code == 429


def test_mod_endpoints_reject_normal_users_and_logged_out_clients(
    auth_client,
):
    calls = [
        ("get", "/api/mod/reports", None),
        (
            "post",
            "/api/mod/hide",
            {"target_type": "incident", "target_id": 1, "reason": "spam"},
        ),
        (
            "post",
            "/api/mod/restore",
            {"target_type": "incident", "target_id": 1},
        ),
        ("post", "/api/mod/reports/1/dismiss", {"note": None}),
        ("post", "/api/mod/users/tester/ban", {"reason": "spam"}),
        ("post", "/api/mod/users/tester/unban", {"reason": "spam"}),
        ("get", "/api/mod/log", None),
    ]
    with TestClient(app) as anonymous:
        for method, path, body in calls:
            for test_client, expected in ((auth_client, 403), (anonymous, 401)):
                call = getattr(test_client, method)
                response = (
                    call(path, json=body) if body is not None else call(path)
                )
                assert response.status_code == expected, (method, path, expected)


def test_owner_queue_shows_preview_counts_and_reporters(
    auth_client, reporter_client, owner_client, post_incident
):
    incident = post_incident(auth_client, description="Broken bin").json()
    _report(reporter_client, "incident", incident["id"])
    with TestClient(app) as watcher:
        signup = watcher.post(
            "/api/auth/signup", json={"handle": "watcher", "password": "password123"}
        )
        assert signup.status_code == 201
        assert _report(watcher, "incident", incident["id"]).status_code == 201

    queue = owner_client.get("/api/mod/reports").json()
    entry = next(
        item
        for item in queue
        if item["target_type"] == "incident"
        and item["target_id"] == incident["id"]
    )
    assert entry["open_reports"] == 2
    assert set(entry["reporter_handles"]) == {"reporter", "watcher"}
    assert entry["target"]["kind"] == "incident"
    assert entry["target"]["category"] == "pothole"
    assert entry["target"]["text"] == "Broken bin"
    assert entry["target"]["thumb_url"] is not None


def test_hide_and_restore_settle_open_reports(
    auth_client, reporter_client, owner_client, post_incident, session
):
    incident = post_incident(auth_client).json()
    _report(reporter_client, "incident", incident["id"])

    hidden = owner_client.post(
        "/api/mod/hide",
        json={
            "target_type": "incident",
            "target_id": incident["id"],
            "reason": "spam",
            "note": "duplicate advert",
        },
    )
    assert hidden.status_code == 200
    assert auth_client.get(f"/api/incidents/{incident['id']}").status_code == 404
    session.expire_all()
    report = session.scalar(select(ContentReport))
    assert report.status == "actioned"
    assert report.handled_at is not None

    restored = owner_client.post(
        "/api/mod/restore",
        json={"target_type": "incident", "target_id": incident["id"]},
    )
    assert restored.status_code == 200
    assert auth_client.get(f"/api/incidents/{incident['id']}").status_code == 200
    session.expire_all()
    assert session.scalar(select(ContentReport)).status == "dismissed"

    log = owner_client.get("/api/mod/log").json()
    assert [row["action"] for row in log] == ["restore", "hide"]


def test_hiding_a_reported_entry_alone_gives_422(
    auth_client, owner_client, post_incident
):
    incident = post_incident(auth_client).json()
    response = owner_client.post(
        "/api/mod/hide",
        json={
            "target_type": "event",
            "target_id": incident["events"][0]["id"],
            "reason": "spam",
        },
    )
    assert response.status_code == 422


def test_a_hidden_entry_leaves_its_incident_open(
    auth_client, owner_client, post_incident
):
    incident = post_incident(auth_client).json()
    note = auth_client.post(
        f"/api/incidents/{incident['id']}/events",
        json={"type": "note", "note": "a normal note"},
    ).json()

    hidden = owner_client.post(
        "/api/mod/hide",
        json={"target_type": "event", "target_id": note["id"], "reason": "abuse"},
    )
    assert hidden.status_code == 200

    detail = auth_client.get(f"/api/incidents/{incident['id']}").json()
    shown = next(event for event in detail["events"] if event["id"] == note["id"])
    assert shown["visibility"] == "hidden"
    assert shown["note"] is None


def test_ban_ends_sessions_and_login_gives_403(
    auth_client, reporter_client, owner_client, monkeypatch
):
    monkeypatch.setattr("app.auth.GRIEVANCE_CONTACT", "help@example.com")

    banned = owner_client.post(
        "/api/mod/users/reporter/ban", json={"reason": "abuse"}
    )
    assert banned.status_code == 200
    assert reporter_client.get("/api/auth/me").status_code == 401

    refused = reporter_client.post(
        "/api/auth/login", json={"handle": "reporter", "password": "password123"}
    )
    assert refused.status_code == 403
    assert "help@example.com" in refused.json()["detail"]


def test_unban_restores_login(auth_client, reporter_client, owner_client):
    owner_client.post("/api/mod/users/reporter/ban", json={"reason": "abuse"})
    unbanned = owner_client.post(
        "/api/mod/users/reporter/unban", json={"reason": "spam"}
    )
    assert unbanned.status_code == 200

    login = reporter_client.post(
        "/api/auth/login", json={"handle": "reporter", "password": "password123"}
    )
    assert login.status_code == 200


def test_owner_cannot_ban_themselves(owner_client):
    response = owner_client.post(
        "/api/mod/users/owner/ban", json={"reason": "abuse"}
    )
    assert response.status_code == 422


def test_every_owner_action_writes_exactly_one_log_row(
    auth_client, reporter_client, owner_client, post_incident, session
):
    incident = post_incident(auth_client).json()
    other = post_incident(auth_client, lat=13.0001, lng=80.0001).json()
    report = _report(reporter_client, "incident", other["id"]).json()

    actions = [
        (
            "/api/mod/hide",
            {
                "target_type": "incident",
                "target_id": incident["id"],
                "reason": "spam",
            },
        ),
        (
            "/api/mod/restore",
            {"target_type": "incident", "target_id": incident["id"]},
        ),
        (f"/api/mod/reports/{report['id']}/dismiss", {"note": None}),
        ("/api/mod/users/reporter/ban", {"reason": "abuse"}),
        ("/api/mod/users/reporter/unban", {"reason": "spam"}),
    ]
    for path, body in actions:
        before = session.scalar(select(func.count()).select_from(ModerationLog))
        response = owner_client.post(path, json=body)
        assert response.status_code == 200, path
        session.expire_all()
        after = session.scalar(select(func.count()).select_from(ModerationLog))
        assert after == before + 1, path

    session.expire_all()
    rows = list(
        session.scalars(select(ModerationLog).order_by(ModerationLog.id))
    )
    assert [row.action for row in rows] == [
        "hide",
        "restore",
        "dismiss",
        "ban",
        "unban",
    ]
