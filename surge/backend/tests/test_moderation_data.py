import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.db import engine
from app.models import ContentReport, Event, Incident, ModerationLog, User


def test_new_tables_exist():
    names = set(inspect(engine).get_table_names())
    assert {"content_reports", "moderation_log"} <= names
    assert "strikes" not in names
    assert "appeals" not in names


def test_defaults_are_visible_and_open(session):
    incident = Incident(category="pothole", lat=13.0, lng=80.0)
    session.add(incident)
    session.flush()
    incident.events.append(Event(type="note"))
    session.flush()

    reporter = User(handle="reporter", handle_lower="reporter", password_hash="x")
    session.add(reporter)
    session.flush()
    report = ContentReport(
        reporter_id=reporter.id,
        target_type="incident",
        target_id=incident.id,
        reason="spam",
    )
    session.add(report)
    session.flush()

    assert incident.visibility == "visible"
    assert incident.events[0].visibility == "visible"
    assert report.status == "open"


def test_incident_visibility_check_rejects_a_bad_value(session):
    session.add(
        Incident(category="pothole", lat=13.0, lng=80.0, visibility="pending")
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_event_visibility_check_rejects_a_bad_value(session):
    incident = Incident(category="pothole", lat=13.0, lng=80.0)
    session.add(incident)
    session.flush()

    session.add(Event(incident_id=incident.id, type="note", visibility="pending"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_one_report_per_reporter_and_target(session):
    reporter = User(handle="reporter", handle_lower="reporter", password_hash="x")
    session.add(reporter)
    session.flush()

    for _ in range(2):
        session.add(
            ContentReport(
                reporter_id=reporter.id,
                target_type="incident",
                target_id=7,
                reason="spam",
            )
        )
    with pytest.raises(IntegrityError):
        session.flush()


def test_log_action_check_rejects_a_bad_value(session):
    session.add(ModerationLog(action="shadow_ban"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_me_says_owner_for_the_owner_handle_in_any_case(client):
    response = client.post(
        "/api/auth/signup", json={"handle": "Owner", "password": "password123"}
    )
    assert response.status_code == 201
    assert client.get("/api/auth/me").json() == {"handle": "Owner", "is_owner": True}


def test_me_says_not_owner_for_other_users(auth_client):
    assert auth_client.get("/api/auth/me").json() == {
        "handle": "tester",
        "is_owner": False,
    }
