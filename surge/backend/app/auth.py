import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import GRIEVANCE_CONTACT, OWNER_HANDLE, TRUST_PROXY_HEADERS, get_session
from .models import AuthEvent, AuthSession, User
from .rules import handle_is_allowed
from .security import hash_password, hash_token, new_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])

COOKIE_NAME = "surge_session"
SESSION_DAYS = 30

SIGNUP_LIMIT = 5
SIGNUP_WINDOW = timedelta(hours=1)
LOGIN_HANDLE_LIMIT = 5
LOGIN_IP_LIMIT = 20
LOGIN_WINDOW = timedelta(minutes=15)

_LOGIN_ERROR = "wrong handle or password"
_DUMMY_HASH = hash_password("dummy-password-for-timing")


def _suspended_message() -> str:
    """Explain a ban and how to appeal."""
    if GRIEVANCE_CONTACT:
        return f"this account is suspended; contact {GRIEVANCE_CONTACT} to appeal"
    return "this account is suspended; contact the app owner to appeal"


class Credentials(BaseModel):
    handle: str = Field(min_length=3, max_length=20, pattern=r"^[A-Za-z0-9_]+$")
    password: str = Field(min_length=8, max_length=128)


def _cookie_secure() -> bool:
    return os.environ.get("COOKIE_SECURE", "false").strip().lower() == "true"


def _client_ip(request: Request) -> str:
    """Return the visitor address, or the proxy's when forwarding is trusted."""
    if TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("cf-connecting-ip")
        if not forwarded:
            forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _count_events(
    session: Session,
    event: str,
    since: datetime,
    *,
    ip: str | None = None,
    handle: str | None = None,
) -> int:
    """Count an event type in the window, optionally by IP or handle."""
    stmt = (
        select(func.count())
        .select_from(AuthEvent)
        .where(AuthEvent.event == event, AuthEvent.created_at >= since)
    )
    if ip is not None:
        stmt = stmt.where(AuthEvent.ip == ip)
    if handle is not None:
        stmt = stmt.where(AuthEvent.handle_tried == handle)
    return session.scalar(stmt)


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_DAYS * 24 * 60 * 60,
        httponly=True,
        samesite="lax",
        path="/",
        secure=_cookie_secure(),
    )


def _create_session(session: Session, user: User) -> str:
    """Create a session row and return the raw token."""
    token = new_token()
    session.add(
        AuthSession(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS),
        )
    )
    session.commit()
    return token


def _user_from_request(request: Request, session: Session) -> User | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None

    record = session.scalar(
        select(AuthSession).where(AuthSession.token_hash == hash_token(token))
    )
    if record is None or record.expires_at <= datetime.now(timezone.utc):
        return None

    user = session.get(User, record.user_id)
    if user is None or user.is_banned:
        return None
    return user


def optional_user(
    request: Request, session: Session = Depends(get_session)
) -> User | None:
    """Return the logged-in user if there is one, otherwise None."""
    return _user_from_request(request, session)


def current_user(
    request: Request, session: Session = Depends(get_session)
) -> User:
    """Return the logged-in user or raise 401."""
    user = _user_from_request(request, session)
    if user is None:
        raise HTTPException(status_code=401, detail="not logged in")
    return user


@router.post("/signup", status_code=201)
def signup(
    payload: Credentials,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    """Create a user and log them in."""
    ip = _client_ip(request)
    since = datetime.now(timezone.utc) - SIGNUP_WINDOW
    if _count_events(session, "signup", since, ip=ip) >= SIGNUP_LIMIT:
        raise HTTPException(status_code=429, detail="too many signups")

    handle_lower = payload.handle.lower()
    if not handle_is_allowed(payload.handle):
        raise HTTPException(status_code=422, detail="that handle is not allowed")
    if session.scalar(select(User.id).where(User.handle_lower == handle_lower)):
        raise HTTPException(status_code=409, detail="handle already taken")

    user = User(
        handle=payload.handle,
        handle_lower=handle_lower,
        password_hash=hash_password(payload.password),
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="handle already taken")

    session.add(
        AuthEvent(
            event="signup", ip=ip, handle_tried=handle_lower, user_id=user.id
        )
    )
    token = _create_session(session, user)
    _set_session_cookie(response, token)
    return {"handle": user.handle}


@router.post("/login")
def login(
    payload: Credentials,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    """Log in with a handle and password."""
    ip = _client_ip(request)
    handle_lower = payload.handle.lower()
    since = datetime.now(timezone.utc) - LOGIN_WINDOW

    too_many = _count_events(
        session, "login_fail", since, handle=handle_lower
    ) >= LOGIN_HANDLE_LIMIT or _count_events(
        session, "login_fail", since, ip=ip
    ) >= LOGIN_IP_LIMIT
    if too_many:
        raise HTTPException(status_code=429, detail="too many login attempts")

    user = session.scalar(select(User).where(User.handle_lower == handle_lower))
    password_hash = user.password_hash if user else _DUMMY_HASH

    if user is None or not verify_password(password_hash, payload.password):
        session.add(
            AuthEvent(
                event="login_fail",
                ip=ip,
                handle_tried=handle_lower,
                user_id=user.id if user else None,
            )
        )
        session.commit()
        raise HTTPException(status_code=401, detail=_LOGIN_ERROR)

    if user.is_banned:
        raise HTTPException(status_code=403, detail=_suspended_message())

    session.add(
        AuthEvent(event="login_ok", ip=ip, handle_tried=handle_lower, user_id=user.id)
    )
    token = _create_session(session, user)
    _set_session_cookie(response, token)
    return {"handle": user.handle}


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    """Delete the current session and clear the cookie."""
    ip = _client_ip(request)
    token = request.cookies.get(COOKIE_NAME)
    if token:
        record = session.scalar(
            select(AuthSession).where(AuthSession.token_hash == hash_token(token))
        )
        if record is not None:
            session.add(AuthEvent(event="logout", ip=ip, user_id=record.user_id))
            session.delete(record)
            session.commit()
    response.delete_cookie(COOKIE_NAME, path="/")


def is_owner(user: User) -> bool:
    """Return whether the user is the configured owner handle."""
    return bool(OWNER_HANDLE) and user.handle_lower == OWNER_HANDLE.lower()


def require_owner(user: User = Depends(current_user)) -> User:
    """Return the owner or raise 403."""
    if not is_owner(user):
        raise HTTPException(status_code=403, detail="owner only")
    return user


@router.get("/me")
def me(user: User = Depends(current_user)):
    """Return the current user's handle and owner flag."""
    return {"handle": user.handle, "is_owner": is_owner(user)}
