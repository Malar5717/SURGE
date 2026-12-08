from datetime import datetime, timezone

import pytest
from PIL import Image
from sqlalchemy import select

from app.logic import haversine_m
from app.models import Event, Incident, User


def _files(uploads):
    return sorted(path.name for path in uploads.glob("*"))


@pytest.fixture
def add_evidence(make_jpeg):
    counter = [0]

    def post(
        client,
        incident_id,
        *,
        kind="still_there",
        lat=13.0,
        lng=80.0,
        accuracy_m=10.0,
        note=None,
        captured_at=None,
        photo=None,
    ):
        if photo is None:
            photo = make_jpeg(seed=100 + counter[0])
            counter[0] += 1
        data = {
            "type": kind,
            "lat": str(lat),
            "lng": str(lng),
            "accuracy_m": str(accuracy_m),
            "captured_at": (
                captured_at
                if captured_at is not None
                else datetime.now(timezone.utc).isoformat()
            ),
        }
        if note is not None:
            data["note"] = note
        return client.post(
            f"/api/incidents/{incident_id}/evidence",
            data=data,
            files={"photo": ("photo.jpg", photo, "image/jpeg")},
        )

    return post


def test_evidence_requires_login(
    auth_client, post_incident, add_evidence
):
    incident_id = post_incident(auth_client).json()["id"]
    auth_client.cookies.clear()

    assert add_evidence(auth_client, incident_id).status_code == 401


def test_evidence_for_a_missing_incident_gives_404(auth_client, add_evidence):
    assert add_evidence(auth_client, 9999).status_code == 404


def test_bad_evidence_type_gives_422(auth_client, post_incident, add_evidence):
    incident_id = post_incident(auth_client).json()["id"]

    assert add_evidence(auth_client, incident_id, kind="maybe").status_code == 422


@pytest.mark.parametrize("kind", ["still_there", "fixed"])
def test_valid_evidence_creates_event_with_photo_and_reading(
    auth_client, post_incident, add_evidence, session, uploads, kind
):
    incident_id = post_incident(auth_client).json()["id"]
    lat, lng = 13.0001, 80.0

    response = add_evidence(
        auth_client, incident_id, kind=kind, lat=lat, lng=lng, note="  still bad  "
    )
    assert response.status_code == 201

    body = response.json()
    assert body["type"] == kind
    assert body["note"] == "still bad"
    assert body["photo_url"].startswith("/api/photos/")
    assert body["thumb_url"].endswith("_t.jpg")
    assert body["distance_m"] == float(
        round(haversine_m(lat, lng, 13.0, 80.0) / 5) * 5
    )
    assert "lat" not in body and "lng" not in body

    detail = auth_client.get(f"/api/incidents/{incident_id}").json()
    listed = next(event for event in detail["events"] if event["id"] == body["id"])
    assert listed["distance_m"] == body["distance_m"]

    stored = session.get(Event, body["id"])
    assert stored.lat == pytest.approx(lat)
    assert stored.lng == pytest.approx(lng)
    assert stored.accuracy_m == 10.0
    assert stored.photo_file and stored.thumb_file
    assert (uploads / stored.photo_file).exists()
    assert (uploads / stored.thumb_file).exists()


def test_point_too_far_from_the_incident_gives_422(
    auth_client, post_incident, add_evidence, uploads
):
    incident_id = post_incident(auth_client).json()["id"]
    before = len(_files(uploads))

    response = add_evidence(auth_client, incident_id, lat=13.01)
    assert response.status_code == 422
    assert "m away" in response.json()["detail"]
    assert "within" in response.json()["detail"]
    assert len(_files(uploads)) == before


def test_point_just_inside_radius_plus_accuracy_is_accepted(
    auth_client, post_incident, add_evidence
):
    incident_id = post_incident(auth_client).json()["id"]

    response = add_evidence(auth_client, incident_id, lat=13.00025, accuracy_m=10)
    assert response.status_code == 201


def test_point_just_outside_radius_plus_accuracy_is_rejected(
    auth_client, post_incident, add_evidence
):
    incident_id = post_incident(auth_client).json()["id"]

    response = add_evidence(auth_client, incident_id, lat=13.00032, accuracy_m=10)
    assert response.status_code == 422


def test_second_evidence_on_the_same_incident_today_gives_429(
    auth_client, post_incident, add_evidence
):
    first = post_incident(auth_client).json()["id"]
    second = post_incident(auth_client).json()["id"]

    assert add_evidence(auth_client, first).status_code == 201
    rejected = add_evidence(auth_client, first)
    assert rejected.status_code == 429
    assert "24 hours" in rejected.json()["detail"]

    assert add_evidence(auth_client, second).status_code == 201


def test_twenty_first_evidence_in_an_hour_gives_429(
    auth_client, add_evidence, session
):
    user = session.scalar(select(User).where(User.handle_lower == "tester"))
    incidents = [
        Incident(category="pothole", lat=13.0, lng=80.0, created_by=user.id)
        for _ in range(21)
    ]
    session.add_all(incidents)
    session.commit()

    for incident in incidents[:20]:
        assert add_evidence(auth_client, incident.id).status_code == 201

    rejected = add_evidence(auth_client, incidents[20].id)
    assert rejected.status_code == 429
    assert "hour" in rejected.json()["detail"]


def test_duplicate_photo_gives_409(
    auth_client, post_incident, add_evidence, make_jpeg
):
    first = post_incident(auth_client).json()["id"]
    second = post_incident(auth_client).json()["id"]
    photo = make_jpeg(seed=999, size=(900, 700))

    assert add_evidence(auth_client, first, photo=photo).status_code == 201
    rejected = add_evidence(auth_client, second, photo=photo)
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["existing_incident_id"] == first


def test_note_longer_than_280_gives_422(
    auth_client, post_incident, add_evidence, uploads
):
    incident_id = post_incident(auth_client).json()["id"]
    before = len(_files(uploads))

    assert add_evidence(auth_client, incident_id, note="x" * 281).status_code == 422
    assert len(_files(uploads)) == before


def test_stored_evidence_photo_has_no_exif(
    auth_client, post_incident, add_evidence, session, uploads, make_jpeg
):
    incident_id = post_incident(auth_client).json()["id"]
    exif = Image.Exif()
    exif[0x0112] = 6
    photo = make_jpeg(seed=500, exif=exif.tobytes())

    response = add_evidence(auth_client, incident_id, photo=photo)
    assert response.status_code == 201

    stored = session.get(Event, response.json()["id"])
    with Image.open(uploads / stored.photo_file) as image:
        assert dict(image.getexif()) == {}


@pytest.mark.parametrize("event_type", ["reported", "still_there", "fixed"])
def test_events_endpoint_rejects_non_note_types(
    auth_client, post_incident, event_type
):
    incident_id = post_incident(auth_client).json()["id"]

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events",
        json={"type": event_type, "note": "text"},
    )
    assert response.status_code == 422
    assert "evidence" in response.json()["detail"]
