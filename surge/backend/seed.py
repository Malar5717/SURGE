"""Reset the main database and load sample incidents around Chennai."""

import secrets
import shutil
import sys
from datetime import datetime, timedelta, timezone
from io import BytesIO

from PIL import Image, ImageDraw
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.db import (
    Base,
    DEMO_PASSWORD as SETTING_DEMO_PASSWORD,
    STORAGE_BACKEND,
    SessionLocal,
    UPLOAD_DIR,
    engine,
)
from app.models import (
    AuthSession,
    ContentReport,
    Event,
    Incident,
    IncidentLink,
    ModerationLog,
    User,
)
from app.photos import process_photo
from app.security import hash_password

DEMO_USERS = ("asha", "ravi", "meena")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", None)
PRODUCTION_FLAG = "--yes-this-is-production"

AREAS = {
    "Anna Nagar": (13.0850, 80.2101),
    "T. Nagar": (13.0418, 80.2341),
    "Adyar": (13.0067, 80.2570),
    "Mylapore": (13.0339, 80.2699),
    "Velachery": (12.9791, 80.2210),
    "Tambaram": (12.9249, 80.1000),
    "Porur": (13.0358, 80.1560),
    "Kodambakkam": (13.0500, 80.2200),
    "Egmore": (13.0790, 80.2600),
    "Besant Nagar": (13.0000, 80.2700),
}

# (area, category, description)
SEED = [
    ("Anna Nagar", "pothole", "Deep pothole near the bus stop"),
    ("Anna Nagar", "pothole", "Second pothole on the same stretch"),
    ("Anna Nagar", "road_damage", "Sunken road holding rainwater"),
    ("Anna Nagar", "garbage", "Overflowing bin outside the market"),
    ("Anna Nagar", "waterlogging", "Water knee-deep after last night's rain"),
    ("T. Nagar", "pothole", "Pothole at the junction"),
    ("T. Nagar", "fallen_tree", "Branch blocking the footpath"),
    ("T. Nagar", "illegal_dumping", "Waste dumped on the pavement"),
    ("T. Nagar", "streetlight", "Streetlight out for three nights"),
    ("Adyar", "fallen_tree", "Tree leaning over the road"),
    ("Adyar", "road_damage", "Broken road near the school"),
    ("Adyar", "waterlogging", "Drain overflow by the park"),
    ("Adyar", "illegal_dumping", "Rubbish piled beside the canal"),
    ("Mylapore", "streetlight", "Dark stretch near the temple"),
    ("Mylapore", "pothole", "Pothole on the narrow lane"),
    ("Mylapore", "garbage", "Bin not cleared for two days"),
    ("Velachery", "waterlogging", "Underpass floods every evening"),
    ("Velachery", "pothole", "Pothole opposite the mall"),
    ("Velachery", "illegal_dumping", "Construction debris on the road"),
    ("Tambaram", "pothole", "Pothole by the railway station"),
    ("Tambaram", "fallen_tree", "Fallen branch after the storm"),
    ("Porur", "streetlight", "Two lights off on the main road"),
    ("Porur", "illegal_dumping", "Waste near the bus depot"),
    ("Kodambakkam", "pothole", "Pothole outside the cinema"),
    ("Kodambakkam", "waterlogging", "Stagnant water for days"),
    ("Egmore", "garbage", "Litter around the station entrance"),
    ("Egmore", "public_property_damage", "Broken footpath slab"),
    ("Besant Nagar", "fallen_tree", "Tree down on the beach road"),
    ("Besant Nagar", "pothole", "Pothole near the beach car park"),
    ("Besant Nagar", "waterlogging", "Water pooling at the corner"),
]

# (index in SEED, note)
NOTES = [
    (0, "Two-wheeler damaged here yesterday"),
    (1, "Still not fixed after a week"),
    (7, "Picked up this morning, thanks"),
    (14, "Water collects here after every rain"),
    (26, "Dangerous for evening walkers"),
]

# Incidents linked into one group each.
CLUSTERS = [
    [0, 1, 2],
    [10, 11, 12],
    [16, 17],
]

# (index in SEED, kind, index in DEMO_USERS, hours after the report, note)
EVIDENCE = [
    (0, "still_there", 1, 6, "Still blocked after the rain"),
    (2, "fixed", 0, 24, "Patched this morning"),
    (5, "still_there", 2, 48, "Water still pooling"),
    (7, "still_there", 1, 72, "Branch is still across the path"),
    (7, "fixed", 2, 120, "Cleared by the corporation"),
    (8, "still_there", 0, 96, "Dumped waste is back"),
    (9, "fixed", 1, 144, "Streetlight replaced"),
    (11, "still_there", 1, 24, "Rubbish pile has grown"),
    (12, "fixed", 2, 48, "Drain cleaned"),
    (16, "still_there", 2, 24, "Underpass flooded again"),
    (17, "fixed", 0, 120, "Pothole filled with gravel"),
    (18, "still_there", 2, 48, "Debris still on the road"),
    (25, "fixed", 1, 72, "Water drained"),
    (26, "still_there", 0, 48, "Litter is back"),
]


# (index in SEED, index in DEMO_USERS, hours after the report, title, text, url)
ARTICLES = [
    (
        0,
        0,
        6,
        "A pothole that keeps coming back",
        "The same stretch is patched every monsoon and opens up again.",
        None,
    ),
    (
        3,
        1,
        12,
        "Residents raise alarm over overflowing bins",
        "Shopkeepers say the market bin has not been cleared for days. The pile "
        "now spills onto the pavement, blocking the entrance to the vegetable "
        "stalls. Residents have complained to the ward office twice, and the last "
        "collection was more than a week ago. On Saturday morning, a group of "
        "volunteers cleared part of the spot, but by evening the bins were full "
        "again. They want a daily collection until the market moves to its new site.",
        "https://example.com/local-news/anna-nagar-bins",
    ),
    (
        4,
        0,
        30,
        "Waterlogging returns after rain",
        None,
        "https://example.net/reports/anna-nagar-flooding",
    ),
    (
        9,
        1,
        80,
        "Fallen tree slows Adyar traffic",
        "Corporation workers cleared one lane by noon.",
        None,
    ),
    (
        12,
        0,
        20,
        "Dumping beside the canal continues",
        "Volunteers cleared the spot last month; the pile is back.",
        "https://example.org/chennai/adyar-canal-dumping",
    ),
    (
        17,
        2,
        60,
        "Road repair work begins in Velachery",
        None,
        "https://example.org/chennai/velachery-road-repair",
    ),
    (
        26,
        2,
        100,
        "Litter around Egmore station",
        None,
        "https://example.com/local-news/egmore-litter",
    ),
]


def _placeholder(index: int) -> bytes:
    """Build a visibly different placeholder JPEG for one seeded incident."""
    width, height = 640, 480
    image = Image.new(
        "RGB",
        (width, height),
        (
            (index * 53) % 180 + 40,
            (index * 97) % 180 + 40,
            (index * 31) % 180 + 40,
        ),
    )
    draw = ImageDraw.Draw(image)
    for x in range(0, width, 60):
        draw.line((x, 0, width - x, height), fill=(20, 20, 20), width=9)
    left = (index * 37) % (width - 120)
    top = (index * 53) % (height - 90)
    draw.rectangle((left, top, left + 120, top + 90), fill=(250, 250, 250))
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


def _snapshot_accounts() -> tuple[list[dict], list[dict]]:
    """Return users and sessions as plain rows before the tables are rebuilt."""
    try:
        with SessionLocal() as session:
            users = [
                dict(row)
                for row in session.execute(
                    text(
                        "SELECT id, handle, handle_lower, password_hash, "
                        "is_banned, created_at FROM users"
                    )
                ).mappings()
            ]
            sessions = [
                {
                    "user_id": record.user_id,
                    "token_hash": record.token_hash,
                    "created_at": record.created_at,
                    "expires_at": record.expires_at,
                }
                for record in session.scalars(select(AuthSession))
            ]
    except SQLAlchemyError:
        return [], []
    return users, sessions


def _restore_accounts(session, users, sessions) -> dict[str, User]:
    """Reinsert saved accounts and keep their sessions working under new ids."""
    restored = {}
    for row in users:
        user = User(
            handle=row["handle"],
            handle_lower=row["handle_lower"],
            password_hash=row["password_hash"],
            is_banned=row["is_banned"],
            created_at=row["created_at"],
        )
        session.add(user)
        session.flush()
        restored[row["id"]] = user
    for row in sessions:
        user = restored.get(row["user_id"])
        if user is not None:
            session.add(
                AuthSession(
                    user_id=user.id,
                    token_hash=row["token_hash"],
                    created_at=row["created_at"],
                    expires_at=row["expires_at"],
                )
            )
    return {user.handle_lower: user for user in restored.values()}


def database_is_local(host) -> bool:
    """Return whether this database host is the owner's machine."""
    return host in LOCAL_HOSTS


def has_production_flag(args) -> bool:
    """Return whether the owner explicitly allowed a hosted seed."""
    return PRODUCTION_FLAG in args


def main():
    if not database_is_local(engine.url.host) and not has_production_flag(
        sys.argv[1:]
    ):
        print(
            "Refusing to seed a database that is not on localhost. "
            f"Pass {PRODUCTION_FLAG} if this is the hosted database."
        )
        raise SystemExit(1)

    demo_password = SETTING_DEMO_PASSWORD or secrets.token_urlsafe(12)
    saved_users, saved_sessions = _snapshot_accounts()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    if STORAGE_BACKEND == "local":
        shutil.rmtree(UPLOAD_DIR, ignore_errors=True)
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    with SessionLocal() as session:
        restored = _restore_accounts(session, saved_users, saved_sessions)
        demo_accounts = []
        for handle in DEMO_USERS:
            user = restored.get(handle)
            if user is None:
                user = User(
                    handle=handle,
                    handle_lower=handle,
                    password_hash=hash_password(demo_password),
                )
                session.add(user)
                session.flush()
            else:
                user.password_hash = hash_password(demo_password)
            demo_accounts.append(user)

        users = demo_accounts

        incidents = []
        now = datetime.now(timezone.utc)
        for i, (area, category, description) in enumerate(SEED):
            base_lat, base_lng = AREAS[area]
            lat = base_lat + ((i % 5) - 2) * 0.00005
            lng = base_lng + ((i % 7) - 3) * 0.00005
            creator = users[i % len(users)]
            photo = process_photo(_placeholder(i))
            created = now - timedelta(days=(i % 10) + 1, hours=(i * 7) % 24)
            incident = Incident(
                category=category,
                lat=lat,
                lng=lng,
                description=description,
                created_by=creator.id,
                created_at=created,
            )
            incident.events.append(
                Event(
                    type="reported",
                    created_by=creator.id,
                    photo_file=photo.photo_file,
                    thumb_file=photo.thumb_file,
                    phash=photo.phash,
                    captured_at=created,
                    created_at=created,
                )
            )
            session.add(incident)
            incidents.append(incident)
        session.flush()

        note_events = []
        for index, note in NOTES:
            event = Event(
                incident_id=incidents[index].id,
                type="note",
                note=note,
                created_by=users[(index + 1) % len(users)].id,
                created_at=incidents[index].created_at + timedelta(hours=2),
            )
            session.add(event)
            note_events.append(event)
        session.flush()

        for index, user_index, after_hours, title, text, url in ARTICLES:
            incident = incidents[index]
            session.add(
                Event(
                    incident_id=incident.id,
                    type="article",
                    title=title,
                    note=text,
                    url=url,
                    created_by=users[user_index].id,
                    created_at=incident.created_at + timedelta(hours=after_hours),
                )
            )

        for n, (index, kind, user_index, after_hours, note) in enumerate(EVIDENCE):
            incident = incidents[index]
            created = incident.created_at + timedelta(hours=after_hours)
            photo = process_photo(_placeholder(100 + n))
            session.add(
                Event(
                    incident_id=incident.id,
                    type=kind,
                    note=note,
                    lat=incident.lat + ((n % 3) - 1) * 0.00004,
                    lng=incident.lng + ((n % 5) - 2) * 0.00004,
                    accuracy_m=6.0 + (n % 3) * 2,
                    created_by=users[user_index].id,
                    photo_file=photo.photo_file,
                    thumb_file=photo.thumb_file,
                    phash=photo.phash,
                    captured_at=created,
                    created_at=created,
                )
            )

        reports = [
            ContentReport(
                reporter_id=users[1].id,
                target_type="incident",
                target_id=incidents[6].id,
                reason="fake_or_irrelevant",
                detail="This tree was cleared last week.",
            ),
            ContentReport(
                reporter_id=users[2].id,
                target_type="incident",
                target_id=incidents[6].id,
                reason="spam",
            ),
            ContentReport(
                reporter_id=users[1].id,
                target_type="incident",
                target_id=incidents[21].id,
                reason="other",
                detail="Looks like a duplicate of another post.",
            ),
            ContentReport(
                reporter_id=users[0].id,
                target_type="event",
                target_id=note_events[0].id,
                reason="abuse",
                detail="This note names a neighbour.",
            ),
        ]
        session.add_all(reports)

        hidden_incident = incidents[29]
        hidden_incident.visibility = "hidden"
        hidden_incident.hidden_reason = "fake_or_irrelevant"
        hidden_incident.hidden_at = now - timedelta(hours=3)

        hidden_note = Event(
            incident_id=incidents[15].id,
            type="note",
            note="A removed note containing personal information",
            created_by=users[2].id,
            visibility="hidden",
            hidden_reason="personal_info",
            hidden_at=now - timedelta(hours=2),
            created_at=now - timedelta(hours=2),
        )
        session.add(hidden_note)
        session.flush()

        session.add_all(
            [
                ModerationLog(
                    action="hide",
                    target_type="incident",
                    target_id=hidden_incident.id,
                    user_id=hidden_incident.created_by,
                    reason="fake_or_irrelevant",
                    note="Hidden for the demo.",
                    created_at=hidden_incident.hidden_at,
                ),
                ModerationLog(
                    action="hide",
                    target_type="event",
                    target_id=hidden_note.id,
                    user_id=hidden_note.created_by,
                    reason="personal_info",
                    note="Hidden for the demo.",
                    created_at=hidden_note.hidden_at,
                ),
            ]
        )

        links = 0
        for group in CLUSTERS:
            for left, right in zip(group, group[1:]):
                a, b = sorted((incidents[left].id, incidents[right].id))
                session.add(
                    IncidentLink(
                        incident_a=a,
                        incident_b=b,
                        created_by=users[left % len(users)].id,
                    )
                )
                links += 1

        session.commit()

    print(
        f"Seeded {len(incidents)} incidents, {len(EVIDENCE)} evidence entries, "
        f"{len(NOTES)} notes, {len(ARTICLES)} articles, {len(reports)} reports "
        f"and {links} links."
    )
    print(
        "Demo logins: "
        + ", ".join(DEMO_USERS)
        + f" (password: {demo_password})"
    )


if __name__ == "__main__":
    main()
