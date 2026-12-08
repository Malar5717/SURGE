import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import Event, IncidentLink, User


def _user(session, handle):
    user = User(handle=handle, handle_lower=handle, password_hash="unused")
    session.add(user)
    session.flush()
    return user


def _add(session, incident_id, kind, created_by, minutes_ago):
    created = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    event = Event(
        incident_id=incident_id,
        type=kind,
        created_by=created_by,
        lat=13.0,
        lng=80.0,
        accuracy_m=5.0,
        created_at=created,
        captured_at=created,
    )
    session.add(event)
    return event


def _detail(client, incident_id):
    response = client.get(f"/api/incidents/{incident_id}")
    assert response.status_code == 200
    return response.json()


def test_summary_counts_each_kind_and_distinct_people(
    auth_client, post_incident, session
):
    incident_id = post_incident(auth_client).json()["id"]
    tester = session.scalar(select(User).where(User.handle_lower == "tester"))
    other = _user(session, "other")

    _add(session, incident_id, "still_there", tester.id, 10)
    _add(session, incident_id, "fixed", tester.id, 5)
    _add(session, incident_id, "still_there", other.id, 1)
    session.commit()

    body = _detail(auth_client, incident_id)
    evidence = body["evidence"]

    assert evidence["counts"] == {"reported": 1, "still_there": 2, "fixed": 1}
    assert evidence["distinct_contributors"] == 2
    assert evidence["group_distinct_contributors"] == 2


def test_notes_are_not_counted(auth_client, post_incident, session):
    incident_id = post_incident(auth_client).json()["id"]
    tester = session.scalar(select(User).where(User.handle_lower == "tester"))
    session.add(
        Event(
            incident_id=incident_id,
            type="note",
            note="still broken",
            created_by=tester.id,
        )
    )
    session.commit()

    body = _detail(auth_client, incident_id)
    evidence = body["evidence"]

    assert evidence["counts"] == {"reported": 1, "still_there": 0, "fixed": 0}
    assert evidence["distinct_contributors"] == 1

    reported_at = next(
        event["created_at"] for event in body["events"] if event["type"] == "reported"
    )
    assert evidence["last_evidence_at"] == reported_at


def test_one_person_counts_once(auth_client, post_incident, session):
    incident_id = post_incident(auth_client).json()["id"]
    tester = session.scalar(select(User).where(User.handle_lower == "tester"))

    _add(session, incident_id, "still_there", tester.id, 20)
    _add(session, incident_id, "fixed", tester.id, 1)
    session.commit()

    evidence = _detail(auth_client, incident_id)["evidence"]

    assert evidence["counts"]["still_there"] == 1
    assert evidence["counts"]["fixed"] == 1
    assert evidence["distinct_contributors"] == 1


def test_group_distinct_contributors_spans_linked_incidents(
    auth_client, post_incident, session
):
    first = post_incident(auth_client).json()["id"]
    second = post_incident(auth_client).json()["id"]
    a, b = sorted((first, second))
    session.add(IncidentLink(incident_a=a, incident_b=b))
    other = _user(session, "other")
    _add(session, second, "still_there", other.id, 5)
    session.commit()

    first_body = _detail(auth_client, first)
    assert first_body["evidence"]["distinct_contributors"] == 1
    assert first_body["evidence"]["group_distinct_contributors"] == 2

    second_body = _detail(auth_client, second)
    assert second_body["evidence"]["distinct_contributors"] == 2
    assert second_body["evidence"]["group_distinct_contributors"] == 2


def test_last_evidence_at_is_the_newest_summary_event(
    auth_client, post_incident, session
):
    incident_id = post_incident(auth_client).json()["id"]
    tester = session.scalar(select(User).where(User.handle_lower == "tester"))

    _add(session, incident_id, "still_there", tester.id, 30)
    _add(session, incident_id, "fixed", tester.id, 20)
    session.commit()

    body = _detail(auth_client, incident_id)
    newest = max(
        datetime.fromisoformat(event["created_at"])
        for event in body["events"]
        if event["type"] in ("reported", "still_there", "fixed")
    )
    assert datetime.fromisoformat(body["evidence"]["last_evidence_at"]) == newest


def test_incident_list_reports_evidence_count(auth_client, post_incident, session):
    covered = post_incident(auth_client).json()["id"]
    plain = post_incident(auth_client).json()["id"]
    tester = session.scalar(select(User).where(User.handle_lower == "tester"))

    _add(session, covered, "still_there", tester.id, 20)
    _add(session, covered, "fixed", tester.id, 10)
    session.commit()

    listed = {item["id"]: item for item in auth_client.get("/api/incidents").json()}
    assert listed[covered]["evidence_count"] == 2
    assert listed[plain]["evidence_count"] == 0


def test_no_status_wording_in_the_response(auth_client, post_incident, session):
    incident_id = post_incident(auth_client).json()["id"]
    tester = session.scalar(select(User).where(User.handle_lower == "tester"))
    _add(session, incident_id, "still_there", tester.id, 5)
    session.commit()

    text = json.dumps(_detail(auth_client, incident_id)).lower()
    for word in ("status", "open", "resolved", "confirmed", "verified"):
        assert word not in text
