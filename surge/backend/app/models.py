from datetime import datetime
from urllib.parse import urlsplit

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .articles import TITLE_MAX, URL_MAX
from .db import Base
from .moderation import (
    MOD_ACTIONS,
    MOD_NOTE_MAX,
    REASONS,
    REPORT_DETAIL_MAX,
    REPORT_STATUSES,
    REPORT_TARGETS,
    VISIBILITIES,
)

EVENT_TYPES = ("reported", "note", "still_there", "fixed", "article")
AUTH_EVENT_TYPES = ("signup", "login_ok", "login_fail", "logout")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(repr(value) for value in values) + ")"


_TYPE_IN = _in("type", EVENT_TYPES)
_AUTH_EVENT_IN = _in("event", AUTH_EVENT_TYPES)
_VISIBILITY_IN = _in("visibility", VISIBILITIES)
_REPORT_TARGET_IN = _in("target_type", REPORT_TARGETS)
_REPORT_STATUS_IN = _in("status", REPORT_STATUSES)
_REASON_IN = _in("reason", REASONS)
_MOD_ACTION_IN = _in("action", MOD_ACTIONS)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    handle: Mapped[str] = mapped_column(String(20), nullable=False)
    handle_lower: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_banned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AuthSession(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class AuthEvent(Base):
    __tablename__ = "auth_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    handle_tried: Mapped[str | None] = mapped_column(String(20))
    event: Mapped[str] = mapped_column(String(16), nullable=False)
    ip: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(_AUTH_EVENT_IN, name="ck_auth_events_event"),
        Index("ix_auth_events_ip_event_created", "ip", "event", "created_at"),
        Index(
            "ix_auth_events_handle_event_created",
            "handle_tried",
            "event",
            "created_at",
        ),
    )


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    description: Mapped[str | None] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="visible"
    )
    hidden_reason: Mapped[str | None] = mapped_column(String(32))
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    events: Mapped[list["Event"]] = relationship(
        back_populates="incident", order_by="Event.created_at", cascade="all, delete-orphan"
    )
    creator: Mapped[User | None] = relationship(
        lazy="joined", foreign_keys=[created_by]
    )

    @property
    def created_by_handle(self) -> str | None:
        return self.creator.handle if self.creator else None

    @property
    def _reported_event(self) -> "Event | None":
        return next(
            (event for event in self.events if event.type == "reported"), None
        )

    @property
    def photo_url(self) -> str | None:
        event = self._reported_event
        return f"/api/photos/{event.photo_file}" if event and event.photo_file else None

    @property
    def thumb_url(self) -> str | None:
        event = self._reported_event
        return f"/api/photos/{event.thumb_file}" if event and event.thumb_file else None

    __table_args__ = (
        CheckConstraint("lat BETWEEN -90 AND 90", name="ck_incidents_lat"),
        CheckConstraint("lng BETWEEN -180 AND 180", name="ck_incidents_lng"),
        CheckConstraint(_VISIBILITY_IN, name="ck_incidents_visibility"),
        Index("ix_incidents_category_lat_lng", "category", "lat", "lng"),
    )


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(String(TITLE_MAX))
    url: Mapped[str | None] = mapped_column(String(URL_MAX))
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="visible"
    )
    hidden_reason: Mapped[str | None] = mapped_column(String(32))
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    photo_file: Mapped[str | None] = mapped_column(String(64), index=True)
    thumb_file: Mapped[str | None] = mapped_column(String(64), index=True)
    phash: Mapped[str | None] = mapped_column(String(16), index=True)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    incident: Mapped[Incident] = relationship(back_populates="events")
    creator: Mapped[User | None] = relationship(
        lazy="joined", foreign_keys=[created_by]
    )

    @property
    def created_by_handle(self) -> str | None:
        return self.creator.handle if self.creator else None

    @property
    def url_domain(self) -> str | None:
        if not self.url:
            return None
        host = urlsplit(self.url).hostname
        if not host:
            return None
        return host[4:] if host.startswith("www.") else host

    @property
    def photo_url(self) -> str | None:
        return f"/api/photos/{self.photo_file}" if self.photo_file else None

    @property
    def thumb_url(self) -> str | None:
        return f"/api/photos/{self.thumb_file}" if self.thumb_file else None

    __table_args__ = (
        CheckConstraint(_TYPE_IN, name="ck_events_type"),
        CheckConstraint(_VISIBILITY_IN, name="ck_events_visibility"),
    )


class IncidentLink(Base):
    __tablename__ = "incident_links"

    incident_a: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True
    )
    incident_b: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True
    )
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    creator: Mapped[User | None] = relationship(lazy="joined")

    @property
    def created_by_handle(self) -> str | None:
        return self.creator.handle if self.creator else None

    __table_args__ = (CheckConstraint("incident_a < incident_b", name="ck_links_order"),)


class ContentReport(Base):
    __tablename__ = "content_reports"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    reporter_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[str | None] = mapped_column(String(REPORT_DETAIL_MAX))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="open"
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(_REPORT_TARGET_IN, name="ck_reports_target_type"),
        CheckConstraint(_REPORT_STATUS_IN, name="ck_reports_status"),
        CheckConstraint(_REASON_IN, name="ck_reports_reason"),
        UniqueConstraint(
            "reporter_id",
            "target_type",
            "target_id",
            name="uq_reports_reporter_target",
        ),
    )


class ModerationLog(Base):
    __tablename__ = "moderation_log"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(16))
    target_id: Mapped[int | None] = mapped_column(BigInteger)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reason: Mapped[str | None] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(String(MOD_NOTE_MAX))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (CheckConstraint(_MOD_ACTION_IN, name="ck_mod_log_action"),)
