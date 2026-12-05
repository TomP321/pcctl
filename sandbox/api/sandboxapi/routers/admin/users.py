"""Admin users managed from the admin."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlmodel import col, select

from ...accounts import create_user, delete_user, find_user, set_enabled, set_password
from ...context import client_ip, context
from ...models.user import User
from ...security.sessions import COOKIE, require_admin, session_id


class UserView(BaseModel):
    """A user as the admin lists it."""

    id: int
    username: str
    enabled: bool
    created: int
    last_login: int | None


class UserCreate(BaseModel):
    """A user to create."""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(max_length=1024)


class UserChange(BaseModel):
    """Changes to a user; absent fields stay as they are."""

    enabled: bool | None = None
    password: str | None = Field(default=None, max_length=1024)


def view(user: User) -> UserView:
    """Describe a user without the password hash.

    Args:
        user: The stored user.

    Returns:
        The user as listed.
    """
    assert user.id is not None
    return UserView(
        id=user.id, username=user.username, enabled=user.enabled, created=user.created, last_login=user.last_login
    )


def router() -> APIRouter:
    """Build the users router.

    Returns:
        The router of /admin/users.
    """
    routes = APIRouter(prefix="/users")

    @routes.get("")
    def list_users(request: Request) -> list[UserView]:
        """List the users, oldest first."""
        with context(request).db.session() as session:
            return [view(user) for user in session.exec(select(User).order_by(col(User.created), col(User.id))).all()]

    @routes.post("", status_code=201)
    def add_user(request: Request, body: UserCreate, actor: Annotated[User, Depends(require_admin)]) -> UserView:
        """Create an enabled user."""
        with context(request).db.session() as session:
            return view(create_user(session, body.username, body.password, actor.username, client_ip(request)))

    @routes.patch("/{user_id}")
    def edit_user(
        request: Request, user_id: int, body: UserChange, actor: Annotated[User, Depends(require_admin)]
    ) -> UserView:
        """Enable, disable or set the password of a user."""
        ip = client_ip(request)
        with context(request).db.session() as session:
            user = find_user(session, user_id)
            if body.enabled is not None:
                user = set_enabled(session, user, enabled=body.enabled, caller=actor.id, actor=actor.username, ip=ip)
            if body.password is not None:
                # who changes their own password stays signed in here, nowhere else
                own = session_id(context(request), request.cookies.get(COOKIE)) if user.id == actor.id else None
                user = set_password(session, user, body.password, own, actor.username, ip)
            return view(user)

    @routes.delete("/{user_id}", status_code=204)
    def remove_user(request: Request, user_id: int, actor: Annotated[User, Depends(require_admin)]) -> None:
        """Delete a user and their logins."""
        with context(request).db.session() as session:
            delete_user(session, find_user(session, user_id), actor.id, actor.username, client_ip(request))

    return routes
