import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, func, or_, select, text, true
from sqlalchemy.orm import Session, aliased

from . import models  # noqa: F401  (registers tables on Base.metadata)
from .articles import ARTICLES_PER_HOUR, BODY_MAX, TITLE_MAX, URL_MAX
from .auth import current_user, router as auth_router
from .capture import validate_capture
from .categories import CATEGORIES, CATEGORY_BY_SLUG
from .db import Base, SENSITIVE_ENABLED, UPLOAD_DIR, engine, get_session
from .models import Event, Incident, IncidentLink, User
from .logic import find_candidates, group_of, haversine_m, linked_ids, match_radius_m
from .photos import remove_photos

MAX_DESCRIPTION = 280
MAX_LINKS = 3
MAX_NOTE = 280
POSTS_PER_HOUR = 10
EVIDENCE_PER_HOUR = 20
EVIDENCE_PER_INCIDENT_PER_DAY = 1
EVIDENCE_TYPES = ("still_there", "fixed")
EVIDENCE_SUMMARY_TYPES = ("reported",) + EVIDENCE_TYPES
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="SURGE API", version="0.1.0", lifespan=lifespan)
app.include_router(auth_router)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/photos", StaticFiles(directory=UPLOAD_DIR), name="photos")


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    lat: float
    lng: float
    accuracy_m: float | None
    description: str | None
    created_by_handle: str | None
    created_at: datetime
    photo_url: str | None
    thumb_url: str | None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    incident_id: int
    type: str
    note: str | None
    title: str | None
    url: str | None
    url_domain: str | None
    created_by_handle: str | None
    created_at: datetime
    photo_url: str | None
    thumb_url: str | None
    distance_m: float | None = None


class EvidenceCounts(BaseModel):
    reported: int
    still_there: int
    fixed: int


class EvidenceSummary(BaseModel):
    counts: EvidenceCounts
    distinct_contributors: int
    last_evidence_at: datetime | None
    group_distinct_contributors: int


class IncidentDetail(IncidentOut):
    events: list[EventOut]
    linked_incident_ids: list[int]
    group_size: int
    evidence: EvidenceSummary
    article_count: int


class IncidentListOut(IncidentOut):
    evidence_count: int
    article_count: int


class CandidateOut(IncidentOut):
    distance_m: float


class CategoryOut(BaseModel):
    slug: str
    label: str
    group: str
    sensitive: bool
    postable: bool
    radius_m: float


class LinkCreate(BaseModel):
    other_id: int


class LinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    incident_a: int
    incident_b: int
    created_by_handle: str | None
    created_at: datetime


class LinkCoordsOut(BaseModel):
    incident_a: int
    incident_b: int
    a_lat: float
    a_lng: float
    b_lat: float
    b_lng: float


class EventCreate(BaseModel):
    type: Literal["note", "reported", "still_there", "fixed", "article"]
    note: str | None = None
    title: str | None = None
    url: str | None = None


def _plain(value: str) -> str:
    """Remove control characters and trim a plain-text field."""
    return _CONTROL_CHARS.sub("", value).strip()


def _valid_url(value: str) -> bool:
    """Accept only http or https links with a host."""
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return parts.scheme.lower() in ("http", "https") and bool(parts.hostname)


def _article_count(session: Session, incident_id: int) -> int:
    return session.scalar(
        select(func.count())
        .select_from(Event)
        .where(Event.incident_id == incident_id, Event.type == "article")
    )


def _event_out(event: Event) -> EventOut:
    """Serialize an event, adding how far away evidence was recorded."""
    out = EventOut.model_validate(event)
    if event.type in EVIDENCE_TYPES and event.lat is not None and event.lng is not None:
        distance = haversine_m(event.lat, event.lng, event.incident.lat, event.incident.lng)
        out.distance_m = float(round(distance / 5) * 5)
    return out


def _events_for(session: Session, incident_id: int) -> list[Event]:
    """Return an incident's events oldest first."""
    return list(
        session.scalars(
            select(Event)
            .where(Event.incident_id == incident_id)
            .order_by(Event.created_at, Event.id)
        )
    )


def _evidence_summary(session: Session, incident_id: int) -> EvidenceSummary:
    """Count reports and evidence for one incident and its linked group."""
    group_ids = group_of(session, incident_id)
    counts = {kind: 0 for kind in EVIDENCE_SUMMARY_TYPES}
    contributors = set()
    last = None
    for kind, created_by, created_at in session.execute(
        select(Event.type, Event.created_by, Event.created_at).where(
            Event.incident_id == incident_id,
            Event.type.in_(EVIDENCE_SUMMARY_TYPES),
        )
    ):
        counts[kind] += 1
        if created_by is not None:
            contributors.add(created_by)
        if last is None or created_at > last:
            last = created_at
    group_contributors = session.scalar(
        select(func.count(func.distinct(Event.created_by))).where(
            Event.incident_id.in_(group_ids),
            Event.type.in_(EVIDENCE_SUMMARY_TYPES),
            Event.created_by.is_not(None),
        )
    )
    return EvidenceSummary(
        counts=EvidenceCounts(**counts),
        distinct_contributors=len(contributors),
        last_evidence_at=last,
        group_distinct_contributors=group_contributors,
    )


def _detail(session: Session, incident: Incident) -> IncidentDetail:
    return IncidentDetail(
        **IncidentOut.model_validate(incident).model_dump(),
        events=[_event_out(e) for e in _events_for(session, incident.id)],
        linked_incident_ids=linked_ids(session, incident.id),
        group_size=len(group_of(session, incident.id)),
        evidence=_evidence_summary(session, incident.id),
        article_count=_article_count(session, incident.id),
    )


def _get_incident(session: Session, incident_id: int) -> Incident:
    incident = session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return incident


def _require_category(slug: str, *, for_posting: bool = False) -> None:
    """Reject unknown slugs, and sensitive slugs while posting is closed."""
    category = CATEGORY_BY_SLUG.get(slug)
    if category is None:
        raise HTTPException(status_code=422, detail="unknown category")
    if for_posting and category.sensitive and not SENSITIVE_ENABLED:
        raise HTTPException(
            status_code=403, detail="this category is not open for posting yet"
        )


@app.get("/health")
def health(session: Session = Depends(get_session)):
    """Return ok after a successful database round trip."""
    session.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}


@app.get("/categories", response_model=list[CategoryOut])
def list_categories():
    """Return every category with its group and posting status."""
    return [
        CategoryOut(
            slug=category.slug,
            label=category.label,
            group=category.group,
            sensitive=category.sensitive,
            postable=not category.sensitive or SENSITIVE_ENABLED,
            radius_m=category.radius_m,
        )
        for category in CATEGORIES
    ]


@app.post("/incidents", response_model=IncidentDetail, status_code=201)
def create_incident(
    photo: UploadFile = File(...),
    category: str = Form(...),
    lat: float = Form(ge=-90, le=90),
    lng: float = Form(ge=-180, le=180),
    accuracy_m: float = Form(...),
    captured_at: str = Form(...),
    description: str | None = Form(None),
    link_to: Annotated[list[int], Form()] = [],
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """Store a posted incident, its photo-carrying event and any chosen links."""
    now = datetime.now(timezone.utc)
    recent = session.scalar(
        select(func.count())
        .select_from(Incident)
        .where(
            Incident.created_by == user.id,
            Incident.created_at >= now - timedelta(hours=1),
        )
    )
    if recent >= POSTS_PER_HOUR:
        raise HTTPException(status_code=429, detail="too many posts, try again later")

    _require_category(category, for_posting=True)

    if description is not None:
        description = description.strip() or None
    if description is not None and len(description) > MAX_DESCRIPTION:
        raise HTTPException(
            status_code=422,
            detail=f"description is longer than {MAX_DESCRIPTION} characters",
        )

    capture = validate_capture(
        session,
        UPLOAD_DIR,
        photo=photo,
        lat=lat,
        lng=lng,
        accuracy_m=accuracy_m,
        captured_at=captured_at,
        now=now,
    )
    processed = capture.photo

    link_ids = sorted(set(link_to))
    if len(link_ids) > MAX_LINKS:
        remove_photos(UPLOAD_DIR, processed.photo_file, processed.thumb_file)
        raise HTTPException(
            status_code=422, detail=f"at most {MAX_LINKS} links are allowed"
        )
    candidate_ids = {
        incident.id
        for _, incident in find_candidates(
            session, category, lat, lng, accuracy_m
        )
    }
    if any(other_id not in candidate_ids for other_id in link_ids):
        remove_photos(UPLOAD_DIR, processed.photo_file, processed.thumb_file)
        raise HTTPException(
            status_code=422, detail="can only link to nearby suggested incidents"
        )

    incident = Incident(
        category=category,
        lat=lat,
        lng=lng,
        accuracy_m=accuracy_m,
        description=description,
        created_by=user.id,
    )
    incident.events.append(
        Event(
            type="reported",
            created_by=user.id,
            photo_file=processed.photo_file,
            thumb_file=processed.thumb_file,
            phash=processed.phash,
            captured_at=capture.taken_at,
        )
    )
    session.add(incident)
    try:
        session.flush()
        for other_id in link_ids:
            a, b = sorted((incident.id, other_id))
            session.add(
                IncidentLink(incident_a=a, incident_b=b, created_by=user.id)
            )
        session.commit()
    except Exception:
        session.rollback()
        remove_photos(UPLOAD_DIR, processed.photo_file, processed.thumb_file)
        raise
    session.refresh(incident)
    return _detail(session, incident)


@app.get("/incidents", response_model=list[IncidentListOut])
def list_incidents(
    session: Session = Depends(get_session),
    min_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    max_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    min_lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
    max_lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
):
    """List incidents, optionally limited to a lat/lng bounding box."""
    stmt = select(Incident)
    if min_lat is not None:
        stmt = stmt.where(Incident.lat >= min_lat)
    if max_lat is not None:
        stmt = stmt.where(Incident.lat <= max_lat)
    if min_lng is not None:
        stmt = stmt.where(Incident.lng >= min_lng)
    if max_lng is not None:
        stmt = stmt.where(Incident.lng <= max_lng)
    incidents = list(session.scalars(stmt.order_by(Incident.id)))
    evidence_counts = {
        incident_id: count
        for incident_id, count in session.execute(
            select(Event.incident_id, func.count())
            .where(
                Event.incident_id.in_([incident.id for incident in incidents]),
                Event.type.in_(EVIDENCE_TYPES),
            )
            .group_by(Event.incident_id)
        )
    }
    article_counts = {
        incident_id: count
        for incident_id, count in session.execute(
            select(Event.incident_id, func.count())
            .where(
                Event.incident_id.in_([incident.id for incident in incidents]),
                Event.type == "article",
            )
            .group_by(Event.incident_id)
        )
    }
    return [
        IncidentListOut(
            **IncidentOut.model_validate(incident).model_dump(),
            evidence_count=evidence_counts.get(incident.id, 0),
            article_count=article_counts.get(incident.id, 0),
        )
        for incident in incidents
    ]


@app.get("/incidents/candidates", response_model=list[CandidateOut])
def incident_candidates(
    category: str,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lng: Annotated[float, Query(ge=-180, le=180)],
    accuracy_m: float | None = None,
    session: Session = Depends(get_session),
):
    """Return up to three nearby incidents of the same category, nearest first."""
    _require_category(category)
    return [
        CandidateOut(
            **IncidentOut.model_validate(incident).model_dump(),
            distance_m=round(distance, 1),
        )
        for distance, incident in find_candidates(
            session, category, lat, lng, accuracy_m
        )
    ]


@app.get("/incidents/{incident_id}", response_model=IncidentDetail)
def get_incident(incident_id: int, session: Session = Depends(get_session)):
    """Return one incident with its events, oldest first."""
    return _detail(session, _get_incident(session, incident_id))


@app.post(
    "/incidents/{incident_id}/events",
    response_model=EventOut,
    status_code=201,
)
def add_event(
    incident_id: int,
    payload: EventCreate,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """Append a note or an article to an incident."""
    incident = _get_incident(session, incident_id)

    if payload.type == "note":
        if payload.title is not None or payload.url is not None:
            raise HTTPException(
                status_code=422, detail="a note cannot have a title or a link"
            )
        note = _plain(payload.note or "")
        if not note:
            raise HTTPException(status_code=422, detail="note is required")
        if len(note) > MAX_NOTE:
            raise HTTPException(
                status_code=422,
                detail=f"note is longer than {MAX_NOTE} characters",
            )
        event = Event(
            incident_id=incident.id,
            type="note",
            note=note,
            created_by=user.id,
        )

    elif payload.type == "article":
        title = _plain(payload.title or "")
        if not title:
            raise HTTPException(status_code=422, detail="title is required")
        if len(title) > TITLE_MAX:
            raise HTTPException(
                status_code=422,
                detail=f"title is longer than {TITLE_MAX} characters",
            )

        text = _plain(payload.note or "")
        if not text:
            text = None
        if text is not None and len(text) > BODY_MAX:
            raise HTTPException(
                status_code=422,
                detail=f"article text is longer than {BODY_MAX} characters",
            )

        link = (payload.url or "").strip() or None
        if link is not None:
            if len(link) > URL_MAX:
                raise HTTPException(
                    status_code=422,
                    detail=f"link is longer than {URL_MAX} characters",
                )
            if not _valid_url(link):
                raise HTTPException(
                    status_code=422,
                    detail="link must start with http:// or https:// and include a host",
                )

        if text is None and link is None:
            raise HTTPException(
                status_code=422, detail="an article needs some text or a link"
            )

        hourly = session.scalar(
            select(func.count())
            .select_from(Event)
            .where(
                Event.created_by == user.id,
                Event.type == "article",
                Event.created_at >= datetime.now(timezone.utc) - timedelta(hours=1),
            )
        )
        if hourly >= ARTICLES_PER_HOUR:
            raise HTTPException(
                status_code=429, detail="too many articles, try again later"
            )

        event = Event(
            incident_id=incident.id,
            type="article",
            title=title,
            note=text,
            url=link,
            created_by=user.id,
        )

    else:
        raise HTTPException(
            status_code=422,
            detail="evidence goes through POST /incidents/{id}/evidence",
        )

    session.add(event)
    session.commit()
    session.refresh(event)
    return _event_out(event)


@app.post(
    "/incidents/{incident_id}/evidence",
    response_model=EventOut,
    status_code=201,
)
def add_evidence(
    incident_id: int,
    photo: UploadFile = File(...),
    type: Literal["still_there", "fixed"] = Form(...),
    lat: float = Form(ge=-90, le=90),
    lng: float = Form(ge=-180, le=180),
    accuracy_m: float = Form(...),
    captured_at: str = Form(...),
    note: str | None = Form(None),
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """Add a still-there or fixed photo taken near the incident."""
    now = datetime.now(timezone.utc)
    incident = _get_incident(session, incident_id)

    hourly = session.scalar(
        select(func.count())
        .select_from(Event)
        .where(
            Event.created_by == user.id,
            Event.type.in_(EVIDENCE_TYPES),
            Event.created_at >= now - timedelta(hours=1),
        )
    )
    if hourly >= EVIDENCE_PER_HOUR:
        raise HTTPException(
            status_code=429, detail="too much evidence in the last hour, try again later"
        )

    same_incident = session.scalar(
        select(func.count())
        .select_from(Event)
        .where(
            Event.incident_id == incident.id,
            Event.created_by == user.id,
            Event.type.in_(EVIDENCE_TYPES),
            Event.created_at >= now - timedelta(hours=24),
        )
    )
    if same_incident >= EVIDENCE_PER_INCIDENT_PER_DAY:
        raise HTTPException(
            status_code=429,
            detail="you already added evidence to this incident in the last 24 hours",
        )

    if note is not None:
        note = note.strip() or None
    if note is not None and len(note) > MAX_NOTE:
        raise HTTPException(
            status_code=422,
            detail=f"note is longer than {MAX_NOTE} characters",
        )

    capture = validate_capture(
        session,
        UPLOAD_DIR,
        photo=photo,
        lat=lat,
        lng=lng,
        accuracy_m=accuracy_m,
        captured_at=captured_at,
        now=now,
    )
    files = (capture.photo.photo_file, capture.photo.thumb_file)

    distance = haversine_m(lat, lng, incident.lat, incident.lng)
    allowed = match_radius_m(incident.category, accuracy_m)
    if distance > allowed:
        remove_photos(UPLOAD_DIR, *files)
        raise HTTPException(
            status_code=422,
            detail=(
                f"you are about {round(distance)} m away; "
                f"you need to be within {round(allowed)} m"
            ),
        )

    event = Event(
        incident_id=incident.id,
        type=type,
        note=note,
        lat=lat,
        lng=lng,
        accuracy_m=accuracy_m,
        created_by=user.id,
        photo_file=capture.photo.photo_file,
        thumb_file=capture.photo.thumb_file,
        phash=capture.photo.phash,
        captured_at=capture.taken_at,
    )
    session.add(event)
    try:
        session.commit()
    except Exception:
        session.rollback()
        remove_photos(UPLOAD_DIR, *files)
        raise
    session.refresh(event)
    return _event_out(event)


@app.post("/incidents/{incident_id}/links", response_model=LinkOut, status_code=201)
def create_link(
    incident_id: int,
    payload: LinkCreate,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """Link this incident to another one."""
    incident = _get_incident(session, incident_id)
    if payload.other_id == incident_id:
        raise HTTPException(status_code=422, detail="an incident cannot link to itself")
    other = _get_incident(session, payload.other_id)

    a, b = sorted((incident.id, other.id))
    if session.get(IncidentLink, (a, b)) is not None:
        raise HTTPException(status_code=409, detail="link already exists")

    link = IncidentLink(incident_a=a, incident_b=b, created_by=user.id)
    session.add(link)
    session.commit()
    session.refresh(link)
    return link


@app.delete("/incidents/{incident_id}/links/{other_id}", status_code=204)
def delete_link(
    incident_id: int,
    other_id: int,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """Remove a link the current user created."""
    a, b = sorted((incident_id, other_id))
    link = session.get(IncidentLink, (a, b))
    if link is None:
        raise HTTPException(status_code=404, detail="link not found")
    if link.created_by != user.id:
        raise HTTPException(status_code=403, detail="only the creator can delete this link")
    session.delete(link)
    session.commit()


@app.get("/links", response_model=list[LinkCoordsOut])
def list_links(
    session: Session = Depends(get_session),
    min_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    max_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    min_lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
    max_lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
):
    """List links, keeping any with at least one end inside the box."""
    a = aliased(Incident)
    b = aliased(Incident)
    stmt = (
        select(
            IncidentLink.incident_a,
            IncidentLink.incident_b,
            a.lat,
            a.lng,
            b.lat,
            b.lng,
        )
        .join(a, a.id == IncidentLink.incident_a)
        .join(b, b.id == IncidentLink.incident_b)
        .order_by(IncidentLink.incident_a, IncidentLink.incident_b)
    )

    def inside(side):
        conditions = []
        if min_lat is not None:
            conditions.append(side.lat >= min_lat)
        if max_lat is not None:
            conditions.append(side.lat <= max_lat)
        if min_lng is not None:
            conditions.append(side.lng >= min_lng)
        if max_lng is not None:
            conditions.append(side.lng <= max_lng)
        return and_(*conditions) if conditions else true()

    if any(v is not None for v in (min_lat, max_lat, min_lng, max_lng)):
        stmt = stmt.where(or_(inside(a), inside(b)))

    return [
        LinkCoordsOut(
            incident_a=link_a,
            incident_b=link_b,
            a_lat=alat,
            a_lng=alng,
            b_lat=blat,
            b_lng=blng,
        )
        for link_a, link_b, alat, alng, blat, blng in session.execute(stmt)
    ]
