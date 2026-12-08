from datetime import datetime, timedelta, timezone

import pytest

from app.articles import BODY_MAX, TITLE_MAX, URL_MAX
from app.models import Event, Incident


def _article(**overrides):
    body = {"type": "article", "title": "Road story"}
    body.update(overrides)
    return body


def _old_incident(session, lat=13.0, lng=80.0):
    when = datetime.now(timezone.utc) - timedelta(days=30)
    incident = Incident(category="pothole", lat=lat, lng=lng, created_at=when)
    incident.events.append(Event(type="reported", created_at=when, captured_at=when))
    session.add(incident)
    session.commit()
    return incident.id


def test_article_requires_login(auth_client, post_incident):
    incident_id = post_incident(auth_client).json()["id"]
    auth_client.cookies.clear()

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events", json=_article()
    )
    assert response.status_code == 401


def test_logged_in_user_can_post_an_article(auth_client, post_incident):
    incident_id = post_incident(auth_client).json()["id"]

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events",
        json=_article(title="Clean-up begins", note="Volunteers cleared the drain."),
    )
    assert response.status_code == 201
    body = response.json()
    assert body["type"] == "article"
    assert body["title"] == "Clean-up begins"
    assert body["note"] == "Volunteers cleared the drain."
    assert body["created_by_handle"] == "tester"
    assert "created_by" not in body


def test_missing_title_gives_422(auth_client, post_incident):
    incident_id = post_incident(auth_client).json()["id"]

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events",
        json={"type": "article", "note": "Some text"},
    )
    assert response.status_code == 422


def test_article_needs_text_or_link(auth_client, post_incident):
    incident_id = post_incident(auth_client).json()["id"]

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events", json=_article()
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "extra",
    [{"note": "A text-only story"}, {"url": "https://example.com/story"}],
)
def test_text_only_and_link_only_articles_work(
    auth_client, post_incident, extra
):
    incident_id = post_incident(auth_client).json()["id"]

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events", json=_article(**extra)
    )
    assert response.status_code == 201
    if "note" in extra:
        assert response.json()["note"] == extra["note"]
    if "url" in extra:
        assert response.json()["url"] == extra["url"]


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,hello",
        "ftp://example.com/file",
        "example.com/story",
        "http://",
    ],
)
def test_bad_links_give_422(auth_client, post_incident, url):
    incident_id = post_incident(auth_client).json()["id"]

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events", json=_article(url=url)
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "extra",
    [
        {"title": "x" * (TITLE_MAX + 1)},
        {"title": "Story", "note": "x" * (BODY_MAX + 1)},
        {"title": "Story", "url": "https://example.com/" + "x" * URL_MAX},
    ],
)
def test_over_long_fields_give_422(auth_client, post_incident, extra):
    incident_id = post_incident(auth_client).json()["id"]

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events", json=_article(**extra)
    )
    assert response.status_code == 422


def test_control_characters_are_stripped(auth_client, post_incident):
    incident_id = post_incident(auth_client).json()["id"]

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events",
        json=_article(title="Clean\x00 title", note="Body\x07 text\nsecond line"),
    )
    assert response.status_code == 201
    assert response.json()["title"] == "Clean title"
    assert response.json()["note"] == "Body text\nsecond line"


def test_url_domain_drops_www(auth_client, post_incident):
    incident_id = post_incident(auth_client).json()["id"]

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events",
        json=_article(url="https://www.example.com/story"),
    )
    assert response.status_code == 201
    assert response.json()["url_domain"] == "example.com"


def test_eleventh_article_in_an_hour_gives_429(
    auth_client, post_incident
):
    incident_id = post_incident(auth_client).json()["id"]

    for number in range(10):
        response = auth_client.post(
            f"/api/incidents/{incident_id}/events",
            json=_article(title=f"Story {number}", note="Some text"),
        )
        assert response.status_code == 201

    response = auth_client.post(
        f"/api/incidents/{incident_id}/events",
        json=_article(title="Story 11", note="Some text"),
    )
    assert response.status_code == 429


@pytest.mark.parametrize(
    "extra", [{"title": "A title"}, {"url": "https://example.com/story"}]
)
def test_note_cannot_carry_a_title_or_link(auth_client, post_incident, extra):
    incident_id = post_incident(auth_client).json()["id"]
    body = {"type": "note", "note": "Just a note", **extra}

    response = auth_client.post(f"/api/incidents/{incident_id}/events", json=body)
    assert response.status_code == 422


def test_article_count_in_list_and_detail(auth_client, post_incident):
    incident_id = post_incident(auth_client).json()["id"]
    for title in ("First story", "Second story"):
        response = auth_client.post(
            f"/api/incidents/{incident_id}/events",
            json=_article(title=title, note="Some text"),
        )
        assert response.status_code == 201

    detail = auth_client.get(f"/api/incidents/{incident_id}").json()
    assert detail["article_count"] == 2

    listed = next(
        item
        for item in auth_client.get("/api/incidents").json()
        if item["id"] == incident_id
    )
    assert listed["article_count"] == 2


def test_old_article_does_not_make_a_candidate_but_a_note_does(
    auth_client, session
):
    article_incident = _old_incident(session, lat=13.0, lng=80.0)
    note_incident = _old_incident(session, lat=13.0, lng=80.0)

    response = auth_client.post(
        f"/api/incidents/{article_incident}/events", json=_article(note="Some text")
    )
    assert response.status_code == 201
    response = auth_client.post(
        f"/api/incidents/{note_incident}/events",
        json={"type": "note", "note": "Still here"},
    )
    assert response.status_code == 201

    candidates = auth_client.get(
        "/api/incidents/candidates",
        params={"category": "pothole", "lat": 13.0, "lng": 80.0},
    )
    assert candidates.status_code == 200
    ids = {item["id"] for item in candidates.json()}
    assert article_incident not in ids
    assert note_incident in ids
