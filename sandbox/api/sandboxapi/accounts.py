"""Create, change and delete admin users; shared by the admin endpoints and the manage commands."""

import re
import time

from sqlalchemy import func
from sqlmodel import Session, col, delete, select

from .audit import record
from .errors import AdminError
from .models.user import LoginAttempt, LoginSession, User
from .security.passwords import hash_password

USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}")
SHORTEST_PASSWORD = 12


def check_password(password: str) -> None:
    """Refuse a password too short or too long.

    Args:
        password: The new password.
    """
    if not SHORTEST_PASSWORD <= len(password) <= 1024:
        raise AdminError(422, f"Passwords have {SHORTEST_PASSWORD} to 1024 characters")


def find_user(session: Session, user_id: int | None = None, username: str | None = None) -> User:
    """Find a user by id or by name.

    Args:
        session: The open database session.
        user_id: The user's id, or None.
        username: The user's name, used when user_id is None.

    Returns:
        The stored user.
    """
    if user_id is not None:
        user = session.get(User, user_id)
    else:
        user = session.exec(select(User).where(func.lower(col(User.username)) == (username or "").lower())).first()
    if user is None:
        raise AdminError(404, f"No user {username or user_id}")
    return user


def create_user(session: Session, username: str, password: str, actor: str, ip: str) -> User:
    """Create an enabled user.

    Args:
        session: The open database session.
        username: The new user's name.
        password: The new user's password.
        actor: Who creates it, for the audit trail.
        ip: The caller's address, for the audit trail.

    Returns:
        The stored user.
    """
    if not USERNAME.fullmatch(username):
        raise AdminError(422, "Usernames use letters, digits, '.', '_', '@' and '-', up to 64 characters")
    check_password(password)
    if session.exec(select(User).where(func.lower(col(User.username)) == username.lower())).first():
        raise AdminError(409, f"A user named {username} exists")
    user = User(username=username, password_hash=hash_password(password), created=int(time.time()))
    session.add(user)
    record(session, actor, "user.created", username, ip)
    session.commit()
    session.refresh(user)
    return user


def keep_one_enabled(session: Session, user: User, caller: int | None) -> None:
    """Refuse to disable or delete the caller or the last enabled user.

    Args:
        session: The open database session.
        user: The user about to be disabled or deleted.
        caller: The id of the logged user making the change, or None from the command line.
    """
    if user.id == caller:
        raise AdminError(409, "You cannot disable or delete yourself")
    others = session.exec(select(User).where(col(User.enabled), col(User.id) != user.id)).first()
    if user.enabled and others is None:
        raise AdminError(409, "At least one enabled user must remain")


def end_logins(session: Session, user: User, kept: str | None = None) -> None:
    """Sign the user out of every login but one.

    Args:
        session: The open database session.
        user: The user whose logins end.
        kept: The login session id that stays, or None to end them all.
    """
    session.execute(
        delete(LoginSession).where(col(LoginSession.user_id) == user.id, col(LoginSession.id) != (kept or ""))
    )


def set_enabled(session: Session, user: User, *, enabled: bool, caller: int | None, actor: str, ip: str) -> User:
    """Enable or disable a user; disabling ends their logins.

    Args:
        session: The open database session.
        user: The user to change.
        enabled: The new state.
        caller: The id of the logged user making the change, or None from the command line.
        actor: Who changes it, for the audit trail.
        ip: The caller's address, for the audit trail.

    Returns:
        The stored user.
    """
    if enabled != user.enabled:
        if not enabled:
            keep_one_enabled(session, user, caller)
            end_logins(session, user)
        user.enabled = enabled
        record(session, actor, "user.enabled" if enabled else "user.disabled", user.username, ip)
        session.commit()
        session.refresh(user)
    return user


def set_password(session: Session, user: User, password: str, kept: str | None, actor: str, ip: str) -> User:
    """Set a user's password, end their other logins and lift a lockout.

    Args:
        session: The open database session.
        user: The user to change.
        password: The new password.
        kept: The login session id that stays signed in, or None.
        actor: Who changes it, for the audit trail.
        ip: The caller's address, for the audit trail.

    Returns:
        The stored user.
    """
    check_password(password)
    user.password_hash = hash_password(password)
    end_logins(session, user, kept)
    session.execute(delete(LoginAttempt).where(col(LoginAttempt.username) == user.username))
    record(session, actor, "user.password", user.username, ip)
    session.commit()
    session.refresh(user)
    return user


def delete_user(session: Session, user: User, caller: int | None, actor: str, ip: str) -> None:
    """Delete a user and their logins.

    Args:
        session: The open database session.
        user: The user to delete.
        caller: The id of the logged user making the change, or None from the command line.
        actor: Who deletes it, for the audit trail.
        ip: The caller's address, for the audit trail.
    """
    keep_one_enabled(session, user, caller)
    end_logins(session, user)
    record(session, actor, "user.deleted", user.username, ip)
    session.delete(user)
    session.commit()
