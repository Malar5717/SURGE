from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import select

from app.capture import MAX_ACCURACY_M, validate_capture
from app.models import Event


def _upload(data):
    return UploadFile(file=BytesIO(data), filename="photo.jpg")


def _now_minus(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def _validate(session, upload_dir, photo, **overrides):
    options = {
        "photo": photo,
        "lat": 13.0,
        "lng": 80.0,
        "accuracy_m": 10.0,
        "captured_at": _now_minus(1),
    }
    options.update(overrides)
    return validate_capture(session, upload_dir, **options)


def test_validate_capture_accepts_a_fresh_photo(session, tmp_path, make_jpeg):
    result = _validate(session, tmp_path, _upload(make_jpeg(seed=1)))

    assert result.photo.photo_file.endswith(".jpg")
    assert (tmp_path / result.photo.photo_file).exists()
    assert (tmp_path / result.photo.thumb_file).exists()


def test_validate_capture_rejects_a_stale_capture_time(
    session, tmp_path, make_jpeg
):
    with pytest.raises(HTTPException) as error:
        _validate(
            session,
            tmp_path,
            _upload(make_jpeg(seed=2)),
            captured_at=_now_minus(20),
        )

    assert error.value.status_code == 422
    assert error.value.detail == "photo is too old"


def test_validate_capture_rejects_accuracy_over_the_limit(
    session, tmp_path, make_jpeg
):
    with pytest.raises(HTTPException) as error:
        _validate(
            session,
            tmp_path,
            _upload(make_jpeg(seed=3)),
            accuracy_m=MAX_ACCURACY_M + 1,
        )

    assert error.value.status_code == 422
    assert error.value.detail == "location accuracy is too low"


def test_validate_capture_rejects_a_point_outside_the_service_area(
    session, tmp_path, make_jpeg
):
    with pytest.raises(HTTPException) as error:
        _validate(
            session, tmp_path, _upload(make_jpeg(seed=4)), lat=12.0, lng=80.0
        )

    assert error.value.status_code == 422
    assert error.value.detail == "location is outside the service area"


def test_validate_capture_rejects_a_non_image(session, tmp_path):
    with pytest.raises(HTTPException) as error:
        _validate(session, tmp_path, _upload(b"not an image"))

    assert error.value.status_code == 422
    assert error.value.detail == "photo must be a JPEG or PNG image"


def test_database_accepts_still_there_and_fixed_events(
    auth_client, post_incident, session
):
    incident_id = post_incident(auth_client).json()["id"]

    session.add_all(
        [
            Event(incident_id=incident_id, type="still_there"),
            Event(incident_id=incident_id, type="fixed"),
        ]
    )
    session.commit()

    types = session.scalars(
        select(Event.type).where(Event.incident_id == incident_id)
    ).all()
    assert set(types) == {"reported", "still_there", "fixed"}
