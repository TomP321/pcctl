"""Security model views with explicit transactional changes."""

import json
import time
from datetime import UTC, datetime
from typing import Any, ClassVar

from markupsafe import Markup
from sqladmin import ModelView, Secret
from sqladmin.fields import JSONField
from sqladmin.filters import BooleanFilter
from sqlalchemy import func
from sqlmodel import col, delete, select
from starlette.requests import Request
from wtforms import PasswordField  # type: ignore[import-untyped]
from wtforms.validators import Optional  # type: ignore[import-untyped]

from .audit import record
from .context import client_ip, context
from .keys_sync import new_key, sync_keys, validate_key
from .models.api_key import ApiKey
from .models.audit import Audit
from .models.user import LoginSession, User
from .security.passwords import hash_password
from .security.sessions import current_user


def badge(model: ApiKey | User, attribute: str) -> Markup:
    """Render an enabled-state badge."""
    return Markup(
        '<span class="badge bg-success">Enabled</span>'
        if model.enabled
        else '<span class="badge bg-secondary">Disabled</span>'
    )


def timestamp(model: ApiKey | User | Audit, attribute: str) -> str:
    """Display UTC timestamps in the administration interface."""
    value = getattr(model, attribute)
    return datetime.fromtimestamp(value, UTC).isoformat(sep=" ", timespec="seconds") if value else "—"


def truncated(model: ApiKey, attribute: str) -> str:
    """Display only a non-secret prefix."""
    return model.value[:8] + "…"


class ListField(JSONField):
    """Render a JSON list, including an empty list."""

    def _value(self) -> str:
        """Return the submitted or stored list."""
        if self.raw_data:
            return str(self.raw_data[0])
        return json.dumps(self.data or [])


class UserAdmin(ModelView, model=User):
    """Manage administrative users."""

    category = "Security"
    column_list: ClassVar[list[Any]] = ["username", "enabled", "created", "last_login"]
    column_details_list = column_list
    column_filters: ClassVar[list[Any]] = [BooleanFilter("enabled")]
    column_formatters: ClassVar[dict[Any, Any]] = {"enabled": badge, "created": timestamp, "last_login": timestamp}
    column_formatters_detail = column_formatters
    form_columns: ClassVar[list[Any]] = ["username", "enabled", "password_hash"]
    form_overrides: ClassVar[dict[Any, Any]] = {"password_hash": PasswordField}
    form_args: ClassVar[dict[Any, Any]] = {
        "password_hash": {
            "label": "Password",
            "validators": [Optional()],
            "description": "Leave blank to keep the existing password.",
        }
    }
    can_export = False
    can_delete = False
    page_size = 25

    async def get_form_data_for_edit(self, obj: User) -> dict[str, Any]:
        """Never place the stored hash into the browser form."""
        return {"username": obj.username, "enabled": obj.enabled, "password_hash": ""}

    async def insert_model(self, request: Request, data: dict[str, Any]) -> User:
        """Create a user with a hashed password."""
        if not data.get("password_hash") or not data.get("username"):
            raise ValueError("Username and password are required")
        if len(data["username"]) > 128 or len(data["password_hash"]) > 1024:
            raise ValueError("Username or password is too long")
        with context(request).db.session() as session:
            if session.exec(select(User).where(User.username == data["username"])).first():
                raise ValueError("Username already exists")
            user = User(
                username=data["username"],
                enabled=data["enabled"],
                created=int(time.time()),
                password_hash=hash_password(data["password_hash"]),
            )
            session.add(user)
            record(session, current_user(request).username, "user.created", user.username, client_ip(request))
            session.commit()
            session.refresh(user)
            return user

    async def update_model(self, request: Request, pk: str, data: dict[str, Any]) -> User:
        """Update a user and revoke sessions on disable or password change."""
        if not data["username"] or len(data["username"]) > 128 or len(data.get("password_hash") or "") > 1024:
            raise ValueError("Invalid username or password length")
        with context(request).db.session() as session:
            user = session.get(User, int(pk))
            if user is None:
                raise ValueError("Unknown user")
            actor = current_user(request).username
            if any(
                other.id != user.id for other in session.exec(select(User).where(User.username == data["username"]))
            ):
                raise ValueError("Username already exists")
            if user.username == "admin" and data["username"] != "admin":
                raise ValueError("The recovery administrator cannot be renamed")
            user.username = data["username"]
            user.enabled = data["enabled"]
            password = data.get("password_hash")
            if password:
                user.password_hash = hash_password(password)
            if not user.enabled or password:
                session.execute(delete(LoginSession).where(col(LoginSession.user_id) == user.id))
            record(session, actor, "user.changed", user.username, client_ip(request))
            session.commit()
            session.refresh(user)
            return user


class ApiKeyAdmin(ModelView, model=ApiKey):
    """Manage program credentials."""

    category = "Security"
    column_list: ClassVar[list[Any]] = ["name", "value", "enabled", "allowed_ips", "scopes", "created", "last_used"]
    column_details_list = column_list
    column_formatters: ClassVar[dict[Any, Any]] = {
        "value": truncated,
        "enabled": badge,
        "created": timestamp,
        "last_used": timestamp,
    }
    column_formatters_detail = column_formatters
    column_filters: ClassVar[list[Any]] = [BooleanFilter("enabled")]
    form_columns: ClassVar[list[Any]] = ["name", "enabled", "allowed_ips", "scopes"]
    form_overrides: ClassVar[dict[Any, Any]] = {"allowed_ips": ListField, "scopes": ListField}
    form_args: ClassVar[dict[Any, Any]] = {
        "allowed_ips": {"default": [], "description": "JSON list of IP addresses or CIDR networks; [] allows any IP."},
        "scopes": {"default": ["mcp"], "description": 'JSON list: "mcp", "api", or both.'},
    }
    can_export = False
    page_size = 25

    async def check_can_edit(self, request: Request, model: ApiKey) -> bool:
        """Protect the internal credential."""
        return model.name != "admin-ui"

    async def check_can_delete(self, request: Request, model: ApiKey) -> bool:
        """Protect the internal credential."""
        return model.name != "admin-ui"

    async def insert_model(self, request: Request, data: dict[str, Any]) -> ApiKey:
        """Create and reveal a key once."""
        if data["name"].lower() == "admin-ui":
            raise ValueError("Reserved key name")
        state = context(request)
        with state.db.session() as session:
            if session.exec(select(ApiKey).where(func.lower(col(ApiKey.name)) == data["name"].lower())).first():
                raise ValueError("Key name already exists")
            key = ApiKey(**data, value=new_key(), created=int(time.time()))
            validate_key(key)
            session.add(key)
            record(session, current_user(request).username, "key.created", key.name, client_ip(request))
            session.commit()
            session.refresh(key)
            sync_keys(state.settings, session)
            Secret.reveal_once(request, key.value, title="API key created")
            return key

    async def update_model(self, request: Request, pk: str, data: dict[str, Any]) -> ApiKey:
        """Update program permissions and synchronize consumers."""
        state = context(request)
        with state.db.session() as session:
            key = session.get(ApiKey, int(pk))
            if key is None or key.name == "admin-ui" or data["name"].lower() == "admin-ui":
                raise ValueError("Protected or unknown key")
            if any(
                other.id != key.id
                for other in session.exec(select(ApiKey).where(func.lower(col(ApiKey.name)) == data["name"].lower()))
            ):
                raise ValueError("Key name already exists")
            action = (
                "key.changed"
                if key.enabled == data["enabled"]
                else ("key.enabled" if data["enabled"] else "key.disabled")
            )
            key.sqlmodel_update(data)
            validate_key(key)
            record(session, current_user(request).username, action, key.name, client_ip(request))
            session.commit()
            session.refresh(key)
            sync_keys(state.settings, session)
            return key

    async def delete_model(self, request: Request, pk: str) -> None:
        """Revoke a program credential."""
        state = context(request)
        with state.db.session() as session:
            key = session.get(ApiKey, int(pk))
            if key is None or key.name == "admin-ui":
                raise ValueError("Protected or unknown key")
            record(session, current_user(request).username, "key.revoked", key.name, client_ip(request))
            session.delete(key)
            session.commit()
            sync_keys(state.settings, session)


class AuditAdmin(ModelView, model=Audit):
    """Review immutable audit records."""

    category = "Security"
    column_list: ClassVar[list[Any]] = ["time", "user", "action", "target", "client_ip"]
    column_formatters: ClassVar[dict[Any, Any]] = {"time": timestamp}
    can_create = False
    can_edit = False
    can_delete = False
    can_export = False
    page_size = 25
