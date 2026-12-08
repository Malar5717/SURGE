from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import func, select

from app.models import Event, Incident, ModerationLog, User


class FakeResponse:
    def __init__(self, results):
        self._results = results

    def raise_for_status(self):
        return None

    def json(self):
        return {"results": self._results}


def flag(*categories):
    values = {name: True for name in categories}
    return {"flagged": True, "categories": values}


CLEAN = {"flagged": False, "categories": {}}


@pytest.fixture
def model(monkeypatch):
    """Switch the model check on and capture calls to the fake API."""
    monkeypatch.setattr("app.moderation_check.MODERATION_API_KEY", "test-key")
    calls = []

    def install(results=None, error=None):
        def fake_post(url, **kwargs):
            calls.append({"url": url, **kwargs})
            if error is not None:
                raise error
            return FakeResponse(results or [])

        monkeypatch.setattr("app.moderation_check.httpx.post", fake_post)
        return calls

    return install


@pytest.fixture
def user_id(session):
    return session.scalar(select(User.id).where(User.handle_lower == "tester"))


@pytest.fixture
def add_evidence(make_jpeg):
    counter = [0]

    def post(client, incident_id, *, note=None):
        photo = make_jpeg(seed=400 + counter[0])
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


def test_no_key_means_no_call(monkeypatch, auth_client, post_incident):
    monkeypatch.setattr("app.moderation_check.MODERATION_API_KEY", "")

    def fail(*args, **kwargs):
        raise AssertionError("the API must not be called")

    monkeypatch.setattr("app.moderation_check.httpx.post", fail)
    response = post_incident(auth_client, description="A pothole on the road")
    assert response.status_code == 201


def test_a_clean_result_lets_the_post_through(auth_client, post_incident, model):
    model([CLEAN, CLEAN])
    response = post_incident(auth_client, description="A pothole on the road")
    assert response.status_code == 201


def test_flagged_text_gives_422_and_saves_nothing(
    auth_client, post_incident, uploads, session, user_id, model
):
    calls = model([flag("harassment"), CLEAN])
    response = post_incident(auth_client, description="you are a fool")
    assert response.status_code == 422

    detail = response.json()["detail"]
    assert detail["code"] == "content_flagged"
    assert "abusive or threatening language" in detail["message"]
    assert detail["categories"] == ["abusive or threatening language"]
    assert "harassment" not in str(detail)
    assert "you are a fool" not in str(detail)

    assert len(calls) == 1
    assert session.scalar(select(func.count()).select_from(Incident)) == 0
    assert list(uploads.iterdir()) == []

    row = session.scalar(select(ModerationLog))
    assert row.action == "model_warn"
    assert row.actor_id is None
    assert row.user_id == user_id
    assert row.note == "harassment"


def test_flagged_photo_gives_422_and_removes_files(
    auth_client, post_incident, uploads, session, model
):
    model([CLEAN, flag("sexual")])
    response = post_incident(auth_client, description="A pothole on the road")
    assert response.status_code == 422
    assert response.json()["detail"]["categories"] == ["sexual content"]
    assert list(uploads.iterdir()) == []
    assert session.scalar(select(func.count()).select_from(Incident)) == 0


def test_a_flagged_note_gives_422(auth_client, post_incident, session, model):
    incident = post_incident(auth_client).json()
    model([flag("harassment")])
    response = auth_client.post(
        f"/api/incidents/{incident['id']}/events",
        json={"type": "note", "note": "you are a fool"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "content_flagged"
    count = session.scalar(
        select(func.count()).select_from(Event).where(Event.type == "note")
    )
    assert count == 0


def test_a_flagged_article_gives_422(auth_client, post_incident, session, model):
    incident = post_incident(auth_client).json()
    model([flag("hate")])
    response = auth_client.post(
        f"/api/incidents/{incident['id']}/events",
        json={"type": "article", "title": "A bad title", "note": "Some text"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["categories"] == ["hateful content"]
    count = session.scalar(
        select(func.count()).select_from(Event).where(Event.type == "article")
    )
    assert count == 0


def test_a_flagged_evidence_photo_gives_422_and_removes_files(
    auth_client, post_incident, add_evidence, uploads, session, model
):
    incident = post_incident(auth_client).json()
    before = len(list(uploads.iterdir()))
    model([flag("sexual")])
    response = add_evidence(auth_client, incident["id"])
    assert response.status_code == 422
    assert len(list(uploads.iterdir())) == before
    assert session.scalar(
        select(func.count()).select_from(Event).where(
            Event.type == "still_there"
        )
    ) == 0


def test_the_sixth_warning_in_an_hour_gives_429(
    auth_client, post_incident, session, user_id, model
):
    now = datetime.now(timezone.utc)
    for _ in range(5):
        session.add(
            ModerationLog(
                action="model_warn",
                user_id=user_id,
                note="harassment",
                created_at=now - timedelta(minutes=5),
            )
        )
    session.commit()

    calls = model([flag("harassment"), CLEAN])
    response = post_incident(auth_client)
    assert response.status_code == 429
    assert response.json()["detail"] == "Posting is paused for the rest of this hour"
    assert calls == []


@pytest.mark.parametrize(
    "error", [httpx.HTTPError("down"), httpx.TimeoutException("slow")]
)
def test_an_api_failure_lets_the_post_through(
    auth_client, post_incident, session, user_id, model, error
):
    model(error=error)
    response = post_incident(auth_client, description="A pothole on the road")
    assert response.status_code == 201
    row = session.scalar(select(ModerationLog))
    assert row.action == "model_error"
    assert row.user_id == user_id


def test_photo_violence_is_ignored_for_a_dead_animal(
    auth_client, post_incident, model
):
    model([flag("violence", "violence/graphic")])
    response = post_incident(auth_client, category="dead_animal")
    assert response.status_code == 201


def test_text_is_still_checked_for_a_dead_animal(
    auth_client, post_incident, model
):
    model([flag("harassment"), flag("violence", "violence/graphic")])
    response = post_incident(
        auth_client, category="dead_animal", description="you are a fool"
    )
    assert response.status_code == 422
    assert response.json()["detail"]["categories"] == [
        "abusive or threatening language"
    ]
