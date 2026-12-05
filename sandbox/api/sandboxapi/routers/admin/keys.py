"""API keys managed from the admin."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlmodel import col, select

from ...context import client_ip, context
from ...credentials import INTERNAL, KeyChanges, change_key, create_key, find_key, revoke_key
from ...models.api_key import ApiKey, KeyType
from ...models.user import User
from ...security.sessions import require_admin


class KeyView(BaseModel):
    """A key as the admin lists it, without its value."""

    id: int
    name: str
    type: KeyType
    enabled: bool
    allowed_ips: list[str]
    created: int
    last_used: int | None
    preview: str


class KeyCreated(BaseModel):
    """A new key, with its value shown this once."""

    key: KeyView
    value: str


class KeyCreate(BaseModel):
    """A key to create."""

    name: str = Field(min_length=1, max_length=40)
    type: KeyType = KeyType.mcp
    allowed_ips: list[str] = Field(default_factory=list, max_length=64)


class KeyChange(BaseModel):
    """Changes to a key; absent fields stay as they are."""

    name: str | None = Field(default=None, min_length=1, max_length=40)
    type: KeyType | None = None
    enabled: bool | None = None
    allowed_ips: list[str] | None = Field(default=None, max_length=64)


def view(key: ApiKey) -> KeyView:
    """Describe a key without exposing its value.

    Args:
        key: The stored key.

    Returns:
        The key as listed.
    """
    assert key.id is not None
    return KeyView(
        id=key.id,
        name=key.name,
        type=key.type,
        enabled=key.enabled,
        allowed_ips=key.allowed_ips,
        created=key.created,
        last_used=key.last_used,
        preview=key.value[:8] + "…",
    )


def router() -> APIRouter:
    """Build the API keys router.

    Returns:
        The router of /admin/keys.
    """
    routes = APIRouter(prefix="/keys")

    @routes.get("")
    def list_keys(request: Request) -> list[KeyView]:
        """List the keys, oldest first."""
        with context(request).db.session() as session:
            keys = session.exec(select(ApiKey).order_by(col(ApiKey.created), col(ApiKey.id))).all()
            return [view(key) for key in keys if key.name != INTERNAL]

    @routes.post("", status_code=201)
    def add_key(request: Request, body: KeyCreate, user: Annotated[User, Depends(require_admin)]) -> KeyCreated:
        """Create a key and show its value once."""
        state = context(request)
        with state.db.session() as session:
            key = create_key(
                state.settings, session, body.name, body.type, body.allowed_ips, user.username, client_ip(request)
            )
            return KeyCreated(key=view(key), value=key.value)

    @routes.patch("/{key_id}")
    def edit_key(
        request: Request, key_id: int, body: KeyChange, user: Annotated[User, Depends(require_admin)]
    ) -> KeyView:
        """Enable, disable, rename, retype or restrict a key."""
        state = context(request)
        with state.db.session() as session:
            key = find_key(session, key_id)
            changes = KeyChanges(**body.model_dump())
            return view(change_key(state.settings, session, key, changes, user.username, client_ip(request)))

    @routes.delete("/{key_id}", status_code=204)
    def delete_key(request: Request, key_id: int, user: Annotated[User, Depends(require_admin)]) -> None:
        """Revoke a key for good."""
        state = context(request)
        with state.db.session() as session:
            revoke_key(state.settings, session, find_key(session, key_id), user.username, client_ip(request))

    return routes
