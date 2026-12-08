from datetime import datetime, timezone

from sqlalchemy import select

from app.models import Event, Incident


def _hide_incident(session, incident_id):
    incident = session.get(Incident, incident_id)
    incident.visibility = "hidden"
    incident.hidden_reason = "spam"
    incident.hidden_at = datetime.now(timezone.utc)
    session.commit()


def _hide_event(session, event_id, reason="spam"):
    event = session.get(Event, event_id)
    event.visibility = "hidden"
    event.hidden_reason = reason
    event.hidden_at = datetime.now(timezone.utc)
    session.commit()


def test_hidden_incident_is_missing_from_reads(
    auth_client, owner_client, post_incident, session
):
    incident = post_incident(auth_client, lat=13.0, lng=80.0).json()
    _hide_incident(session, incident["id"])

    listed = auth_client.get("/api/incidents").json()
    assert incident["id"] not in [row["id"] for row in listed]

    candidates = auth_client.get(
        "/api/incidents/candidates",
        params={"category": "pothole", "lat": 13.0, "lng": 80.0},
    ).json()
    assert incident["id"] not in [row["id"] for row in candidates]

    assert auth_client.get(f"/api/incidents/{incident['id']}").status_code == 404

    owner_view = owner_client.get(f"/api/incidents/{incident['id']}")
    assert owner_view.status_code == 200
    assert owner_view.json()["visibility"] == "hidden"
    assert owner_view.json()["hidden_reason"] == "spam"


def test_hidden_linked_incident_leaves_links_and_groups(
    auth_client, owner_client, post_incident, session
):
    first = post_incident(auth_client, lat=13.0, lng=80.0).json()
    second = post_incident(auth_client, lat=13.0, lng=80.0).json()
    link = auth_client.post(
        f"/api/incidents/{first['id']}/links", json={"other_id": second["id"]}
    )
    assert link.status_code == 201

    _hide_incident(session, second["id"])

    assert auth_client.get("/api/links").json() == []
    public_detail = auth_client.get(f"/api/incidents/{first['id']}").json()
    assert public_detail["linked_incident_ids"] == []
    assert public_detail["group_size"] == 1

    owner_detail = owner_client.get(f"/api/incidents/{first['id']}").json()
    assert owner_detail["linked_incident_ids"] == [second["id"]]
    assert owner_detail["group_size"] == 2
    assert len(owner_client.get("/api/links").json()) == 1


def test_hidden_event_shows_a_placeholder_without_content(
    auth_client, owner_client, post_incident, session
):
    incident = post_incident(auth_client, description="heaps of rubbish").json()
    reported = incident["events"][0]
    _hide_event(session, reported["id"])

    public_event = next(
        event
        for event in auth_client.get(f"/api/incidents/{incident['id']}").json()["events"]
        if event["id"] == reported["id"]
    )
    assert public_event["visibility"] == "hidden"
    assert public_event["hidden_reason"] == "spam"
    assert public_event["note"] is None
    assert public_event["photo_url"] is None
    assert public_event["thumb_url"] is None
    assert public_event["created_by_handle"] is None

    owner_event = next(
        event
        for event in owner_client.get(f"/api/incidents/{incident['id']}").json()["events"]
        if event["id"] == reported["id"]
    )
    assert owner_event["visibility"] == "hidden"
    assert owner_event["photo_url"] is not None
    assert owner_event["created_by_handle"] == "tester"


def test_counts_and_summaries_skip_hidden_events(
    auth_client, post_incident, session
):
    incident = post_incident(auth_client).json()
    session.add_all(
        [
            Event(
                incident_id=incident["id"],
                type="still_there",
                note="still there",
                created_by=1,
            ),
            Event(
                incident_id=incident["id"],
                type="article",
                title="A story",
                note="Some text",
                created_by=1,
            ),
        ]
    )
    session.commit()
    session.refresh(session.get(Incident, incident["id"]))
    hidden_ids = [
        event.id
        for event in session.scalars(
            select(Event).where(
                Event.incident_id == incident["id"],
                Event.type.in_(["still_there", "article"]),
            )
        )
    ]
    for event_id in hidden_ids:
        _hide_event(session, event_id)

    detail = auth_client.get(f"/api/incidents/{incident['id']}").json()
    assert detail["evidence"]["counts"]["still_there"] == 0
    assert detail["evidence"]["counts"]["reported"] == 1
    assert detail["evidence"]["distinct_contributors"] == 1
    assert detail["article_count"] == 0

    listed = next(
        row
        for row in auth_client.get("/api/incidents").json()
        if row["id"] == incident["id"]
    )
    assert listed["evidence_count"] == 0
    assert listed["article_count"] == 0


def test_hidden_photo_is_404_for_public_and_200_for_owner(
    auth_client, owner_client, post_incident, session
):
    incident = post_incident(auth_client).json()
    photo_url = incident["photo_url"]
    assert auth_client.get(photo_url).status_code == 200

    _hide_event(session, incident["events"][0]["id"])
    assert auth_client.get(photo_url).status_code == 404
    assert owner_client.get(photo_url).status_code == 200

    _hide_incident(session, incident["id"])
    assert auth_client.get(photo_url).status_code == 404
    assert owner_client.get(photo_url).status_code == 200


def test_duplicate_check_still_matches_a_hidden_photo(
    auth_client, post_incident, session, make_jpeg
):
    photo = make_jpeg(seed=42)
    first = post_incident(auth_client, photo=photo).json()
    _hide_incident(session, first["id"])

    again = post_incident(auth_client, lat=13.0001, photo=photo)
    assert again.status_code == 409
    assert again.json()["detail"]["existing_incident_id"] == first["id"]
