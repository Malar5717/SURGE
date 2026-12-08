"""Shared checks for a live photo and the location reading behind it."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .faces import FaceDetectionError
from .models import Event
from .photos import (
    DUP_HAMMING_MAX,
    DUP_WINDOW_DAYS,
    InvalidPhoto,
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_MB,
    PhotoTooLarge,
    ProcessedPhoto,
    hamming_distance,
    process_photo,
    remove_photos,
)

MAX_ACCURACY_M = 100
MAX_CAPTURE_AGE_MIN = 15
MAX_CAPTURE_FUTURE_MIN = 2
SERVICE_AREA = (12.80, 13.30, 79.95, 80.35)  # min_lat, max_lat, min_lng, max_lng


@dataclass(frozen=True)
class Capture:
    lat: float
    lng: float
    accuracy_m: float
    taken_at: datetime
    photo: ProcessedPhoto


def _taken_at(captured_at: str, now: datetime) -> datetime:
    """Parse an ISO 8601 capture time and check it is fresh and not future-dated."""
    try:
        taken_at = datetime.fromisoformat(captured_at)
    except ValueError:
        raise HTTPException(
            status_code=422, detail="captured_at must be an ISO 8601 datetime"
        )
    if taken_at.tzinfo is None:
        taken_at = taken_at.replace(tzinfo=timezone.utc)
    if taken_at < now - timedelta(minutes=MAX_CAPTURE_AGE_MIN):
        raise HTTPException(status_code=422, detail="photo is too old")
    if taken_at > now + timedelta(minutes=MAX_CAPTURE_FUTURE_MIN):
        raise HTTPException(status_code=422, detail="photo time is in the future")
    return taken_at


def _processed_photo(photo: UploadFile, store) -> ProcessedPhoto:
    """Read, size-check and process the uploaded photo."""
    data = photo.file.read()
    if not data:
        raise HTTPException(status_code=422, detail="photo is required")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413, detail=f"photo is larger than {MAX_UPLOAD_MB} MB"
        )
    try:
        return process_photo(data, store)
    except PhotoTooLarge:
        raise HTTPException(
            status_code=413, detail=f"photo is larger than {MAX_UPLOAD_MB} MB"
        )
    except InvalidPhoto:
        raise HTTPException(
            status_code=422, detail="photo must be a JPEG or PNG image"
        )
    except FaceDetectionError:
        raise HTTPException(
            status_code=503,
            detail="photo could not be checked for faces; please try again",
        )


def _reject_duplicate(
    session: Session, store, processed: ProcessedPhoto, now: datetime
) -> None:
    """Reject a photo that a recent event already used."""
    cutoff = now - timedelta(days=DUP_WINDOW_DAYS)
    for existing_hash, existing_id in session.execute(
        select(Event.phash, Event.incident_id).where(
            Event.phash.is_not(None), Event.created_at >= cutoff
        )
    ):
        if hamming_distance(existing_hash, processed.phash) <= DUP_HAMMING_MAX:
            remove_photos(
                processed.photo_file, processed.thumb_file, target=store
            )
            raise HTTPException(
                status_code=409,
                detail={"existing_incident_id": existing_id},
            )


def validate_capture(
    session: Session,
    upload_dir: Path | None = None,
    *,
    photo: UploadFile,
    lat: float,
    lng: float,
    accuracy_m: float,
    captured_at: str,
    now: datetime | None = None,
) -> Capture:
    """Check a location reading and a live photo, returning the processed photo."""
    now = now or datetime.now(timezone.utc)

    min_lat, max_lat, min_lng, max_lng = SERVICE_AREA
    if not (min_lat <= lat <= max_lat and min_lng <= lng <= max_lng):
        raise HTTPException(status_code=422, detail="location is outside the service area")
    if accuracy_m > MAX_ACCURACY_M:
        raise HTTPException(status_code=422, detail="location accuracy is too low")

    taken_at = _taken_at(captured_at, now)
    processed = _processed_photo(photo, upload_dir)
    _reject_duplicate(session, upload_dir, processed, now)
    return Capture(
        lat=lat,
        lng=lng,
        accuracy_m=accuracy_m,
        taken_at=taken_at,
        photo=processed,
    )
