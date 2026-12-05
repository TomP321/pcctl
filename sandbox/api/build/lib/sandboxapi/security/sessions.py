"""Issue and revoke signed server-side browser sessions."""

import secrets
import time

from fastapi import HTTPException, Request
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlmodel import select

from ..audit import record
from ..context import Context, client_ip, context
from ..models.user import LoginAttempt, LoginSession, User
from .passwords import verify_password

COOKIE = "sandbox_session"


def authenticate(state: Context, username: str, password: str, ip: str) -> str | None:
    """Check credentials, throttle failures and issue a signed session."""
    with state.login_lock:
        return verify_login(state, username, password, ip)


def verify_login(state: Context, username: str, password: str, ip: str) -> str | None:
    """Serialize the credential check and its failure-counter update."""
    now = int(time.time())
    with state.db.session() as session:
        user = session.exec(select(User).where(User.username == username)).first()
        attempt = session.get(LoginAttempt, username)
        locked = attempt is not None and attempt.until > now and attempt.failures >= 10
        valid = verify_password(password, user.password_hash if user else state.dummy_hash)
        if locked or not valid or user is None or not user.enabled:
            if not locked:
                if attempt is None or attempt.until <= now:
                    attempt = LoginAttempt(username=username, failures=0, until=now + 60)
                attempt.failures += 1
                if attempt.failures >= 10:
                    attempt.until = now + 60
                session.add(attempt)
            record(session, username, "login.failed", username, ip)
            session.commit()
            return None
        if attempt:
            session.delete(attempt)
        assert user.id is not None
        token = secrets.token_urlsafe(32)
        session.add(LoginSession(id=token, user_id=user.id, expires=now + state.settings.session_seconds))
        user.last_login = now
        record(session, username, "login", username, ip)
        session.commit()
        return URLSafeTimedSerializer(state.settings.secret, salt=COOKIE).dumps(token)


def session_id(state: Context, token: str | None) -> str | None:
    """Decode a signed session identifier."""
    if not token:
        return None
    try:
        value = URLSafeTimedSerializer(state.settings.secret, salt=COOKIE).loads(
            token, max_age=state.settings.session_seconds
        )
        return value if isinstance(value, str) else None
    except BadData:
        return None


def current_user(request: Request) -> User:
    """Require an active session and enabled user."""
    state = context(request)
    token = session_id(state, request.cookies.get(COOKIE))
    with state.db.session() as session:
        login = session.get(LoginSession, token) if token else None
        user = session.get(User, login.user_id) if login and login.expires > time.time() else None
        if user is None or not user.enabled:
            raise HTTPException(401, "Sign in required")
        return user


def logout(request: Request) -> None:
    """Revoke the browser session."""
    state = context(request)
    token = session_id(state, request.cookies.get(COOKIE))
    with state.db.session() as session:
        login = session.get(LoginSession, token) if token else None
        if login:
            user = session.get(User, login.user_id)
            record(session, user.username if user else "", "logout", "", client_ip(request))
            session.delete(login)
            session.commit()


def csrf(request: Request) -> None:
    """Require a non-simple request header for browser changes."""
    if request.headers.get("X-Requested-With") != "sandbox-admin":
        raise HTTPException(403, "Missing CSRF header")


def require_admin(request: Request) -> User:
    """Require a logged user, and the CSRF header for changes.

    Args:
        request: The incoming request.

    Returns:
        The logged user.
    """
    user = current_user(request)
    if request.method not in {"GET", "HEAD"}:
        csrf(request)
    return user
