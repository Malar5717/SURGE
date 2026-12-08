import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, delete, func, or_, select, text, true
from sqlalchemy.orm import Session, aliased

from . import faces, models, moderation_check, storage  # noqa: F401  (registers tables)
from .articles import ARTICLES_PER_HOUR, BODY_MAX, TITLE_MAX, URL_MAX
from .auth import (
    current_user,
    is_owner,
    optional_user,
    require_owner,
    router as auth_router,
)
from .capture import validate_capture
from .categories import CATEGORIES, CATEGORY_BY_SLUG
from .db import (
    DOCS_ENABLED,
    GRIEVANCE_CONTACT,
    Base,
    SENSITIVE_ENABLED,
    engine,
    get_session,
)
from .models import (
    AuthSession,
    ContentReport,
    Event,
    Incident,
    IncidentLink,
    ModerationLog,
    User,
)
from .moderation import (
    MODERATION_WARNINGS_PER_HOUR,
    MOD_NOTE_MAX,
    REASONS,
    REPORT_DETAIL_MAX,
    REPORTS_PER_HOUR,
    REPORT_STATUSES,
)
from .logic import find_candidates, group_of, haversine_m, linked_ids, match_radius_m
from .photos import remove_photos
from .rules import find_personal_info, handle_is_allowed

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
    if faces.BLUR_FACES:
        faces.load_detector()
    yield


app = FastAPI(title="SURGE API", version="0.1.0", lifespan=lifespan)
api = APIRouter(prefix="/api")
app.include_router(auth_router, prefix="/api")
DIST_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Add the standard security headers and hide docs when switched off."""
    path = request.url.path
    docs_path = (
        path == "/redoc"
        or path == "/openapi.json"
        or path == "/docs"
        or path.startswith("/docs/")
    )
    if not DOCS_ENABLED and docs_path:
        response = JSONResponse(status_code=404, content={"detail": "Not Found"})
    else:
        response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(self), geolocation=(self)"
    return response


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
    visibility: str
    hidden_reason: str | None = None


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
    visibility: str
    hidden_reason: str | None = None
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


class ReportCreate(BaseModel):
    target_type: Literal["incident", "event"]
    target_id: int
    reason: str
    detail: str | None = None


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    target_type: str
    target_id: int
    reason: str
    detail: str | None
    status: str
    created_at: datetime


class TargetPreview(BaseModel):
    kind: str
    category: str
    text: str
    thumb_url: str | None


class ReportQueueItem(ReportOut):
    reporter_handle: str | None
    open_reports: int
    reporter_handles: list[str]
    target: TargetPreview


class ModHideIn(BaseModel):
    target_type: Literal["incident", "event"]
    target_id: int
    reason: str
    note: str | None = None


class ModRestoreIn(BaseModel):
    target_type: Literal["incident", "event"]
    target_id: int
    note: str | None = None


class ModNoteIn(BaseModel):
    note: str | None = None


class ModBanIn(BaseModel):
    reason: str
    note: str | None = None


class ModerationLogOut(BaseModel):
    id: int
    actor_handle: str | None
    action: str
    target_type: str | None
    target_id: int | None
    user_handle: str | None
    reason: str | None
    note: str | None
    created_at: datetime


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
        .where(
            Event.incident_id == incident_id,
            Event.type == "article",
            Event.visibility == "visible",
        )
    )


def _event_out(event: Event, user: User | None) -> EventOut:
    """Serialize an event, hiding content from non-owners and adding distance."""
    out = EventOut.model_validate(event)
    owner = user is not None and is_owner(user)
    if event.visibility == "hidden" and not owner:
        out.note = None
        out.title = None
        out.url = None
        out.url_domain = None
        out.created_by_handle = None
        out.photo_url = None
        out.thumb_url = None
    if (
        event.visibility == "visible" or owner
    ) and event.type in EVIDENCE_TYPES and event.lat is not None and event.lng is not None:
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


def _evidence_summary(
    session: Session, incident_id: int, user: User | None
) -> EvidenceSummary:
    """Count reports and evidence for one incident and its linked group."""
    group_ids = group_of(
        session, incident_id, include_hidden=user is not None and is_owner(user)
    )
    counts = {kind: 0 for kind in EVIDENCE_SUMMARY_TYPES}
    contributors = set()
    last = None
    for kind, created_by, created_at in session.execute(
        select(Event.type, Event.created_by, Event.created_at).where(
            Event.incident_id == incident_id,
            Event.type.in_(EVIDENCE_SUMMARY_TYPES),
            Event.visibility == "visible",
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
            Event.visibility == "visible",
        )
    )
    return EvidenceSummary(
        counts=EvidenceCounts(**counts),
        distinct_contributors=len(contributors),
        last_evidence_at=last,
        group_distinct_contributors=group_contributors,
    )


def _detail(session: Session, incident: Incident, user: User | None) -> IncidentDetail:
    owner = user is not None and is_owner(user)
    return IncidentDetail(
        **IncidentOut.model_validate(incident).model_dump(),
        events=[_event_out(e, user) for e in _events_for(session, incident.id)],
        linked_incident_ids=linked_ids(
            session, incident.id, include_hidden=owner
        ),
        group_size=len(group_of(session, incident.id, include_hidden=owner)),
        evidence=_evidence_summary(session, incident.id, user),
        article_count=_article_count(session, incident.id),
    )


def _get_incident(session: Session, incident_id: int) -> Incident:
    incident = session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return incident


def _clean_text(value: str | None, limit: int, field: str) -> str | None:
    """Trim a plain-text field and enforce its limit."""
    if value is None:
        return None
    cleaned = _plain(value) or None
    if cleaned is not None and len(cleaned) > limit:
        raise HTTPException(
            status_code=422, detail=f"{field} is longer than {limit} characters"
        )
    return cleaned


def _reject_personal_info(*values: str | None) -> None:
    """Reject text that looks like it contains a phone, Aadhaar or email."""
    for value in values:
        kind = find_personal_info(value)
        if kind is not None:
            raise HTTPException(
                status_code=422,
                detail=f"text looks like it contains a {kind}; remove it and try again",
            )


def _reason(value: str) -> str:
    if value not in REASONS:
        raise HTTPException(status_code=422, detail="unknown reason")
    return value


def _target(session: Session, target_type: str, target_id: int):
    """Return an incident or event, or raise 404."""
    if target_type == "incident":
        return _get_incident(session, target_id)
    event = session.get(Event, target_id)
    if event is None:
        raise HTTPException(status_code=404, detail="event not found")
    return event


def _target_hidden(target) -> bool:
    if isinstance(target, Incident):
        return target.visibility == "hidden"
    return (
        target.visibility == "hidden"
        or target.incident.visibility == "hidden"
    )


def _target_author(target) -> int | None:
    return target.created_by


def _reports_in_scope(
    session: Session,
    target_type: str,
    target_id: int,
    statuses: tuple[str, ...] = ("open",),
) -> list[ContentReport]:
    """Return reports on a target, including an incident's events."""
    conditions = [
        ContentReport.status.in_(statuses),
        ContentReport.target_type == target_type,
        ContentReport.target_id == target_id,
    ]
    if target_type == "incident":
        event_ids = select(Event.id).where(Event.incident_id == target_id)
        conditions = [
            ContentReport.status.in_(statuses),
            or_(
                and_(
                    ContentReport.target_type == "incident",
                    ContentReport.target_id == target_id,
                ),
                and_(
                    ContentReport.target_type == "event",
                    ContentReport.target_id.in_(event_ids),
                ),
            ),
        ]
    return list(session.scalars(select(ContentReport).where(*conditions)))


def _mark_reports(
    session: Session,
    target_type: str,
    target_id: int,
    status: str,
    now: datetime,
    from_statuses: tuple[str, ...] = ("open",),
) -> None:
    for report in _reports_in_scope(
        session, target_type, target_id, from_statuses
    ):
        report.status = status
        report.handled_at = now


def _preview(session: Session, target_type: str, target_id: int) -> TargetPreview:
    """Build the short target preview used by the queue."""
    target = _target(session, target_type, target_id)
    if isinstance(target, Incident):
        text = target.description or ""
        return TargetPreview(
            kind="incident",
            category=target.category,
            text=text[:120],
            thumb_url=target.thumb_url,
        )
    text = target.note or target.title or ""
    return TargetPreview(
        kind="event",
        category=target.incident.category,
        text=text[:120],
        thumb_url=target.thumb_url,
    )


def _log(
    session: Session,
    actor: User | None,
    action: str,
    *,
    target_type: str | None = None,
    target_id: int | None = None,
    user_id: int | None = None,
    reason: str | None = None,
    note: str | None = None,
) -> None:
    session.add(
        ModerationLog(
            actor_id=actor.id if actor is not None else None,
            action=action,
            target_type=target_type,
            target_id=target_id,
            user_id=user_id,
            reason=reason,
            note=note,
        )
    )


def _handle(session: Session, user_id: int | None) -> str | None:
    if user_id is None:
        return None
    user = session.get(User, user_id)
    return user.handle if user else None


def _require_category(slug: str, *, for_posting: bool = False) -> None:
    """Reject unknown slugs, and sensitive slugs while posting is closed."""
    category = CATEGORY_BY_SLUG.get(slug)
    if category is None:
        raise HTTPException(status_code=422, detail="unknown category")
    if for_posting and category.sensitive and not SENSITIVE_ENABLED:
        raise HTTPException(
            status_code=403, detail="this category is not open for posting yet"
        )


def _model_check(
    session: Session,
    user: User,
    texts: list[str | None],
    image_data: bytes | None,
    category: str,
) -> None:
    """Warn, pause or let the post through before it is saved."""
    if not moderation_check.enabled():
        return

    warnings = session.scalar(
        select(func.count())
        .select_from(ModerationLog)
        .where(
            ModerationLog.action == "model_warn",
            ModerationLog.user_id == user.id,
            ModerationLog.created_at
            >= datetime.now(timezone.utc) - timedelta(hours=1),
        )
    )
    if warnings >= MODERATION_WARNINGS_PER_HOUR:
        raise HTTPException(
            status_code=429, detail="Posting is paused for the rest of this hour"
        )

    try:
        flagged = moderation_check.check_content(texts, image_data, category)
    except moderation_check.ModerationError:
        _log(
            session,
            None,
            "model_error",
            user_id=user.id,
            note="moderation service error",
        )
        session.commit()
        return

    if not flagged:
        return

    _log(
        session,
        None,
        "model_warn",
        user_id=user.id,
        note=", ".join(flagged)[:MOD_NOTE_MAX],
    )
    session.commit()

    reasons = moderation_check.plain_words(flagged)
    raise HTTPException(
        status_code=422,
        detail={
            "code": "content_flagged",
            "message": (
                "This looks like it may break the community rules "
                f"({', '.join(reasons)}). Please reword it or retake the photo, "
                "then try again."
            ),
            "categories": reasons,
        },
    )


@api.get("/health")
def health(session: Session = Depends(get_session)):
    """Return ok after a successful database round trip."""
    session.execute(text("SELECT 1"))
    return {
        "status": "ok",
        "database": "ok",
        "grievance_contact": GRIEVANCE_CONTACT or None,
    }


@api.get("/categories", response_model=list[CategoryOut])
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


@api.post("/incidents", response_model=IncidentDetail, status_code=201)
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
    _reject_personal_info(description)

    capture = validate_capture(
        session,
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
        remove_photos(processed.photo_file, processed.thumb_file)
        raise HTTPException(
            status_code=422, detail=f"at most {MAX_LINKS} links are allowed"
        )
    candidate_ids = {
        incident.id
        for _, incident in find_candidates(
            session, category, lat, lng, accuracy_m, include_hidden=is_owner(user)
        )
    }
    if any(other_id not in candidate_ids for other_id in link_ids):
        remove_photos(processed.photo_file, processed.thumb_file)
        raise HTTPException(
            status_code=422, detail="can only link to nearby suggested incidents"
        )

    try:
        _model_check(
            session,
            user,
            [description],
            storage.get_storage().load(processed.photo_file),
            category,
        )
    except HTTPException:
        remove_photos(processed.photo_file, processed.thumb_file)
        raise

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
        remove_photos(processed.photo_file, processed.thumb_file)
        raise
    session.refresh(incident)
    return _detail(session, incident, user)


@api.get("/incidents", response_model=list[IncidentListOut])
def list_incidents(
    user: User | None = Depends(optional_user),
    session: Session = Depends(get_session),
    min_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    max_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    min_lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
    max_lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
):
    """List incidents, optionally limited to a lat/lng bounding box."""
    stmt = select(Incident)
    if user is None or not is_owner(user):
        stmt = stmt.where(Incident.visibility == "visible")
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
                Event.visibility == "visible",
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
                Event.visibility == "visible",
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


@api.get("/incidents/candidates", response_model=list[CandidateOut])
def incident_candidates(
    category: str,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lng: Annotated[float, Query(ge=-180, le=180)],
    accuracy_m: float | None = None,
    user: User | None = Depends(optional_user),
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
            session,
            category,
            lat,
            lng,
            accuracy_m,
            include_hidden=user is not None and is_owner(user),
        )
    ]


@api.get("/incidents/{incident_id}", response_model=IncidentDetail)
def get_incident(
    incident_id: int,
    user: User | None = Depends(optional_user),
    session: Session = Depends(get_session),
):
    """Return one incident with its events, oldest first."""
    incident = _get_incident(session, incident_id)
    if incident.visibility == "hidden" and (user is None or not is_owner(user)):
        raise HTTPException(status_code=404, detail="incident not found")
    return _detail(session, incident, user)


@api.post(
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
        _reject_personal_info(note)
        _model_check(session, user, [note], None, incident.category)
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

        _reject_personal_info(title, text)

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

        _model_check(session, user, [title, text], None, incident.category)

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
    return _event_out(event, user)


@api.post(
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
    _reject_personal_info(note)

    capture = validate_capture(
        session,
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
        remove_photos(*files)
        raise HTTPException(
            status_code=422,
            detail=(
                f"you are about {round(distance)} m away; "
                f"you need to be within {round(allowed)} m"
            ),
        )

    try:
        _model_check(
            session,
            user,
            [note],
            storage.get_storage().load(capture.photo.photo_file),
            incident.category,
        )
    except HTTPException:
        remove_photos(*files)
        raise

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
        remove_photos(*files)
        raise
    session.refresh(event)
    return _event_out(event, user)


@api.post("/incidents/{incident_id}/links", response_model=LinkOut, status_code=201)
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


@api.delete("/incidents/{incident_id}/links/{other_id}", status_code=204)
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


@api.post("/reports", response_model=ReportOut, status_code=201)
def create_report(
    payload: ReportCreate,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """Store a report on an incident or one of its timeline entries."""
    reason = _reason(payload.reason)
    detail = _clean_text(payload.detail, REPORT_DETAIL_MAX, "detail")
    hourly = session.scalar(
        select(func.count())
        .select_from(ContentReport)
        .where(
            ContentReport.reporter_id == user.id,
            ContentReport.created_at >= datetime.now(timezone.utc) - timedelta(hours=1),
        )
    )
    if hourly >= REPORTS_PER_HOUR:
        raise HTTPException(status_code=429, detail="too many reports, try again later")

    target = _target(session, payload.target_type, payload.target_id)
    if target.created_by == user.id:
        raise HTTPException(status_code=422, detail="you cannot report your own content")
    if _target_hidden(target):
        raise HTTPException(status_code=409, detail="content is already hidden")
    duplicate = session.scalar(
        select(ContentReport.id).where(
            ContentReport.reporter_id == user.id,
            ContentReport.target_type == payload.target_type,
            ContentReport.target_id == payload.target_id,
        )
    )
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="you already reported this")

    report = ContentReport(
        reporter_id=user.id,
        target_type=payload.target_type,
        target_id=payload.target_id,
        reason=reason,
        detail=detail,
    )
    session.add(report)
    session.commit()
    session.refresh(report)
    return report


@api.get("/mod/reports", response_model=list[ReportQueueItem])
def mod_reports(
    status: str = "open",
    owner: User = Depends(require_owner),
    session: Session = Depends(get_session),
):
    """Return the reports queue, newest first, with target previews."""
    if status not in REPORT_STATUSES:
        raise HTTPException(status_code=422, detail="unknown report status")
    reports = list(
        session.scalars(
            select(ContentReport)
            .where(ContentReport.status == status)
            .order_by(ContentReport.created_at.desc(), ContentReport.id.desc())
        )
    )
    items = []
    for report in reports:
        open_reports = list(
            session.scalars(
                select(ContentReport).where(
                    ContentReport.status == "open",
                    ContentReport.target_type == report.target_type,
                    ContentReport.target_id == report.target_id,
                )
            )
        )
        handles = [
            handle
            for handle in (
                _handle(session, entry.reporter_id) for entry in open_reports
            )
            if handle
        ]
        items.append(
            ReportQueueItem(
                **ReportOut.model_validate(report).model_dump(),
                reporter_handle=_handle(session, report.reporter_id),
                open_reports=len(open_reports),
                reporter_handles=handles,
                target=_preview(session, report.target_type, report.target_id),
            )
        )
    return items


@api.post("/mod/hide")
def mod_hide(
    payload: ModHideIn,
    owner: User = Depends(require_owner),
    session: Session = Depends(get_session),
):
    """Hide an incident or one of its entries and settle its open reports."""
    reason = _reason(payload.reason)
    note = _clean_text(payload.note, MOD_NOTE_MAX, "note")
    target = _target(session, payload.target_type, payload.target_id)
    if _target_hidden(target):
        raise HTTPException(status_code=409, detail="content is already hidden")
    if isinstance(target, Event) and target.type == "reported":
        raise HTTPException(
            status_code=422, detail="hide the incident instead of its reported entry"
        )

    now = datetime.now(timezone.utc)
    target.visibility = "hidden"
    target.hidden_reason = reason
    target.hidden_at = now
    _mark_reports(session, payload.target_type, payload.target_id, "actioned", now)
    _log(
        session,
        owner,
        "hide",
        target_type=payload.target_type,
        target_id=payload.target_id,
        user_id=_target_author(target),
        reason=reason,
        note=note,
    )
    session.commit()
    return {
        "target_type": payload.target_type,
        "target_id": payload.target_id,
        "visibility": "hidden",
    }


@api.post("/mod/restore")
def mod_restore(
    payload: ModRestoreIn,
    owner: User = Depends(require_owner),
    session: Session = Depends(get_session),
):
    """Make a hidden incident or entry visible again."""
    note = _clean_text(payload.note, MOD_NOTE_MAX, "note")
    target = _target(session, payload.target_type, payload.target_id)
    if not _target_hidden(target):
        raise HTTPException(status_code=409, detail="content is not hidden")

    now = datetime.now(timezone.utc)
    target.visibility = "visible"
    target.hidden_reason = None
    target.hidden_at = None
    _mark_reports(
        session,
        payload.target_type,
        payload.target_id,
        "dismissed",
        now,
        from_statuses=("open", "actioned"),
    )
    _log(
        session,
        owner,
        "restore",
        target_type=payload.target_type,
        target_id=payload.target_id,
        user_id=_target_author(target),
        note=note,
    )
    session.commit()
    return {
        "target_type": payload.target_type,
        "target_id": payload.target_id,
        "visibility": "visible",
    }


@api.post("/mod/reports/{report_id}/dismiss")
def mod_dismiss(
    report_id: int,
    payload: ModNoteIn,
    owner: User = Depends(require_owner),
    session: Session = Depends(get_session),
):
    """Dismiss one open report."""
    report = session.get(ContentReport, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="report not found")
    if report.status != "open":
        raise HTTPException(status_code=409, detail="report is not open")
    note = _clean_text(payload.note, MOD_NOTE_MAX, "note")
    target = _target(session, report.target_type, report.target_id)

    report.status = "dismissed"
    report.handled_at = datetime.now(timezone.utc)
    _log(
        session,
        owner,
        "dismiss",
        target_type=report.target_type,
        target_id=report.target_id,
        user_id=_target_author(target),
        reason=report.reason,
        note=note,
    )
    session.commit()
    return {"id": report.id, "status": "dismissed"}


@api.post("/mod/users/{handle}/ban")
def mod_ban(
    handle: str,
    payload: ModBanIn,
    owner: User = Depends(require_owner),
    session: Session = Depends(get_session),
):
    """Ban an account and end its sessions at once."""
    user = session.scalar(select(User).where(User.handle_lower == handle.lower()))
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    if user.id == owner.id:
        raise HTTPException(status_code=422, detail="you cannot ban yourself")
    if user.is_banned:
        raise HTTPException(status_code=409, detail="user is already banned")
    reason = _reason(payload.reason)
    note = _clean_text(payload.note, MOD_NOTE_MAX, "note")

    user.is_banned = True
    session.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    _log(
        session,
        owner,
        "ban",
        target_type="user",
        target_id=user.id,
        user_id=user.id,
        reason=reason,
        note=note,
    )
    session.commit()
    return {"handle": user.handle, "is_banned": True}


@api.post("/mod/users/{handle}/unban")
def mod_unban(
    handle: str,
    payload: ModBanIn,
    owner: User = Depends(require_owner),
    session: Session = Depends(get_session),
):
    """Lift a ban."""
    user = session.scalar(select(User).where(User.handle_lower == handle.lower()))
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    if not user.is_banned:
        raise HTTPException(status_code=409, detail="user is not banned")
    reason = _reason(payload.reason)
    note = _clean_text(payload.note, MOD_NOTE_MAX, "note")

    user.is_banned = False
    _log(
        session,
        owner,
        "unban",
        target_type="user",
        target_id=user.id,
        user_id=user.id,
        reason=reason,
        note=note,
    )
    session.commit()
    return {"handle": user.handle, "is_banned": False}


@api.get("/mod/log", response_model=list[ModerationLogOut])
def mod_log(
    owner: User = Depends(require_owner),
    session: Session = Depends(get_session),
):
    """Return the moderation log, newest first."""
    rows = session.scalars(
        select(ModerationLog).order_by(
            ModerationLog.created_at.desc(), ModerationLog.id.desc()
        )
    )
    return [
        ModerationLogOut(
            id=row.id,
            actor_handle=_handle(session, row.actor_id),
            action=row.action,
            target_type=row.target_type,
            target_id=row.target_id,
            user_handle=_handle(session, row.user_id),
            reason=row.reason,
            note=row.note,
            created_at=row.created_at,
        )
        for row in rows
    ]


@api.get("/photos/{name}")
def get_photo(
    name: str,
    user: User | None = Depends(optional_user),
    session: Session = Depends(get_session),
):
    """Serve a stored photo unless it or its incident is hidden."""
    event = session.scalar(
        select(Event).where(
            or_(Event.photo_file == name, Event.thumb_file == name)
        )
    )
    owner = user is not None and is_owner(user)
    if event is None:
        raise HTTPException(status_code=404, detail="photo not found")
    if (
        event.visibility == "hidden" or event.incident.visibility == "hidden"
    ) and not owner:
        raise HTTPException(status_code=404, detail="photo not found")
    data = storage.get_storage().load(name)
    if data is None:
        raise HTTPException(status_code=404, detail="photo not found")
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=300"},
    )


@api.get("/links", response_model=list[LinkCoordsOut])
def list_links(
    user: User | None = Depends(optional_user),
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
    if user is None or not is_owner(user):
        stmt = stmt.where(
            a.visibility == "visible", b.visibility == "visible"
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


app.include_router(api)


def _app_page(path: str):
    """Serve a built file, or the app page for client-side routes."""
    if path == "api" or path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not Found")
    dist = DIST_DIR.resolve()
    if path:
        target = (dist / path).resolve()
        if target.is_file() and dist in target.parents:
            if target.name == "sw.js":
                return FileResponse(
                    target, headers={"Cache-Control": "no-cache"}
                )
            if target.name == "manifest.webmanifest":
                return FileResponse(
                    target, media_type="application/manifest+json"
                )
            return FileResponse(target)
    index = dist / "index.html"
    if index.is_file():
        return FileResponse(index)
    raise HTTPException(status_code=404, detail="app not built")


@app.get("/", include_in_schema=False)
def app_root():
    return _app_page("")


@app.get("/{path:path}", include_in_schema=False)
def app_fallback(path: str):
    return _app_page(path)
