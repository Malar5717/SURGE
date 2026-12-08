from datetime import datetime, timezone

import pytest

from app.models import User
from app.security import hash_password


@pytest.fixture
def add_evidence(make_jpeg):
    counter = [0]

    def post(client, incident_id, *, note=None):
        photo = make_jpeg(seed=200 + counter[0])
        counter[0] += 1
        data = {
            "type": "still_there",
            "lat": "13.0",
            "lng": "80.0",
            "accuracy_m": "10.0",
            "captured_at": datetime.now(timezone.utc).isoformat(),
        }
        if note is not None:
            data["note"] = note
        return client.post(
            f"/api/incidents/{incident_id}/evidence",
            data=data,
            files={"photo": ("photo.jpg", photo, "image/jpeg")},
        )

    return post


@pytest.mark.parametrize(
    "phone",
    [
        "9876543210",
        "+919876543210",
        "+91 9876543210",
        "09876543210",
        "98765 43210",
        "98765-43210",
    ],
)
def test_a_phone_number_in_a_description_gives_422(
    auth_client, post_incident, phone
):
    response = post_incident(
        auth_client, description=f"Call {phone} about this pothole"
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "phone number" in detail
    assert phone not in detail


def test_a_phone_number_in_a_note_gives_422(auth_client, post_incident):
    incident = post_incident(auth_client).json()
    response = auth_client.post(
        f"/api/incidents/{incident['id']}/events",
        json={"type": "note", "note": "call 98765 43210"},
    )
    assert response.status_code == 422
    assert "phone number" in response.json()["detail"]


def test_a_phone_number_in_an_article_gives_422(auth_client, post_incident):
    incident = post_incident(auth_client).json()
    for body in (
        {"type": "article", "title": "Call 9876543210", "note": "Some text"},
        {"type": "article", "title": "Update", "note": "Call 9876543210"},
    ):
        response = auth_client.post(
            f"/api/incidents/{incident['id']}/events", json=body
        )
        assert response.status_code == 422
        assert "phone number" in response.json()["detail"]


def test_a_phone_number_in_evidence_gives_422(
    auth_client, post_incident, add_evidence
):
    incident = post_incident(auth_client).json()
    response = add_evidence(
        auth_client, incident["id"], note="call 98765-43210"
    )
    assert response.status_code == 422
    assert "phone number" in response.json()["detail"]


@pytest.mark.parametrize(
    "number", ["123456789012", "1234 5678 9012", "1234-5678-9012"]
)
def test_an_aadhaar_style_number_gives_422(
    auth_client, post_incident, number
):
    response = post_incident(auth_client, description=f"ID {number} here")
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "Aadhaar-style number" in detail
    assert number not in detail


def test_an_email_address_gives_422(auth_client, post_incident):
    response = post_incident(
        auth_client, description="Write to someone@example.com"
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "email address" in detail
    assert "someone@example.com" not in detail


def test_ordinary_numbers_in_a_complaint_pass(auth_client, post_incident):
    response = post_incident(
        auth_client, description="3 potholes near bus stop 23"
    )
    assert response.status_code == 201


def test_an_article_link_is_not_scanned(auth_client, post_incident):
    incident = post_incident(auth_client).json()
    response = auth_client.post(
        f"/api/incidents/{incident['id']}/events",
        json={
            "type": "article",
            "title": "Road update",
            "note": "Short update",
            "url": "https://example.com/9876543210",
        },
    )
    assert response.status_code == 201


@pytest.mark.parametrize(
    "handle", ["admin", "Admin_User", "4dm1n", "pol1ce", "surge_fan"]
)
def test_reserved_or_leet_handles_are_rejected(client, handle):
    response = client.post(
        "/api/auth/signup", json={"handle": handle, "password": "password123"}
    )
    assert response.status_code == 422


def test_a_clean_handle_is_accepted(client):
    response = client.post(
        "/api/auth/signup",
        json={"handle": "pothole_watch", "password": "password123"},
    )
    assert response.status_code == 201


def test_existing_users_with_old_handles_can_still_log_in(client, session):
    session.add(
        User(
            handle="admin",
            handle_lower="admin",
            password_hash=hash_password("password123"),
        )
    )
    session.commit()

    response = client.post(
        "/api/auth/login", json={"handle": "admin", "password": "password123"}
    )
    assert response.status_code == 200
    assert client.get("/api/auth/me").json()["handle"] == "admin"
