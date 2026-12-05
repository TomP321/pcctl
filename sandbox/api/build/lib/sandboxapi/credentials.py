"""Create, change and revoke API keys; shared by the admin endpoints and the manage commands."""

import time
from dataclasses import dataclass

from sqlalchemy import func
from sqlmodel import Session, col, select

from .audit import record
from .configuration import Settings
from .errors import AdminError
from .keys_sync import NAME, new_key, sync_keys, validate_key
from .models.api_key import ApiKey, KeyType

INTERNAL = "admin-ui"


@dataclass(frozen=True)
class KeyChanges:
    """Changes to a key; None leaves a field as it is."""

    name: str | None = None
    type: KeyType | None = None
    enabled: bool | None = None
    allowed_ips: list[str] | None = None


def check_name(session: Session, name: str, key_id: int | None) -> None:
    """Refuse an invalid, reserved or taken key name.

    Args:
        session: The open database session.
        name: The requested name.
        key_id: The key being renamed, or None for a new key.
    """
    if not NAME.fullmatch(name):
        raise AdminError(422, "Key names use letters, digits, '.', '_' and '-', up to 40 characters")
    if name.lower() == INTERNAL:
        raise AdminError(403, f"The key name {INTERNAL} is reserved")
    taken = session.exec(select(ApiKey).where(func.lower(col(ApiKey.name)) == name.lower())).first()
    if taken is not None and taken.id != key_id:
        raise AdminError(409, f"A key named {name} exists")


def validated(key: ApiKey) -> None:
    """Normalise the key's networks, refusing an invalid one.

    Args:
        key: The key to check.
    """
    try:
        validate_key(key)
    except ValueError as error:
        raise AdminError(422, f"Invalid allowed IPs of key {key.name}: {error}") from error


def find_key(session: Session, key_id: int | None = None, name: str | None = None) -> ApiKey:
    """Find a key that may be changed, by id or by name.

    Args:
        session: The open database session.
        key_id: The key's id, or None.
        name: The key's name, used when key_id is None.

    Returns:
        The stored key.
    """
    if key_id is not None:
        key = session.get(ApiKey, key_id)
    else:
        key = session.exec(select(ApiKey).where(func.lower(col(ApiKey.name)) == (name or "").lower())).first()
    if key is None:
        raise AdminError(404, f"No key {name or key_id}")
    if key.name == INTERNAL:
        raise AdminError(403, f"The key {INTERNAL} belongs to the admin and cannot be changed")
    return key


def create_key(
    config: Settings,
    session: Session,
    name: str,
    kind: KeyType,
    networks: list[str],
    actor: str,
    ip: str,
    value: str | None = None,
) -> ApiKey:
    """Create an enabled key and publish the key files.

    Args:
        config: The service settings.
        session: The open database session.
        name: The key's name.
        kind: What the key opens.
        networks: The client addresses or networks allowed; empty for any.
        actor: Who creates it, for the audit trail.
        ip: The caller's address, for the audit trail.
        value: The key's value, or None to generate one.

    Returns:
        The stored key, with its value.
    """
    check_name(session, name, None)
    key = ApiKey(name=name, type=kind, allowed_ips=networks, value=value or new_key(), created=int(time.time()))
    validated(key)
    session.add(key)
    record(session, actor, "key.created", f"{name} ({kind})", ip)
    session.commit()
    session.refresh(key)
    sync_keys(config, session)
    return key


def change_key(
    config: Settings,
    session: Session,
    key: ApiKey,
    changes: KeyChanges,
    actor: str,
    ip: str,
) -> ApiKey:
    """Apply the given changes to a key and publish the key files.

    Args:
        config: The service settings.
        session: The open database session.
        key: The key, from find_key.
        changes: The fields to change.
        actor: Who changes it, for the audit trail.
        ip: The caller's address, for the audit trail.

    Returns:
        The stored key.
    """
    actions = []
    if changes.name is not None and changes.name != key.name:
        check_name(session, changes.name, key.id)
        key.name = changes.name
        actions.append("key.renamed")
    if changes.type is not None and changes.type != key.type:
        key.type = changes.type
        actions.append(f"key.type.{key.type}")
    if changes.allowed_ips is not None:
        key.allowed_ips = changes.allowed_ips
        actions.append("key.networks")
    if changes.enabled is not None and changes.enabled != key.enabled:
        key.enabled = changes.enabled
        actions.append("key.enabled" if key.enabled else "key.disabled")
    validated(key)
    for action in actions:
        record(session, actor, action, key.name, ip)
    session.commit()
    session.refresh(key)
    sync_keys(config, session)
    return key


def revoke_key(config: Settings, session: Session, key: ApiKey, actor: str, ip: str) -> None:
    """Delete a key for good and publish the key files.

    Args:
        config: The service settings.
        session: The open database session.
        key: The key, from find_key.
        actor: Who revokes it, for the audit trail.
        ip: The caller's address, for the audit trail.
    """
    record(session, actor, "key.revoked", key.name, ip)
    session.delete(key)
    session.commit()
    sync_keys(config, session)


def set_value(config: Settings, session: Session, key: ApiKey, value: str | None, actor: str, ip: str) -> ApiKey:
    """Give a key a new value, generated or supplied, enable it and publish the key files.

    Args:
        config: The service settings.
        session: The open database session.
        key: The key, from find_key.
        value: The value to set, or None to generate one.
        actor: Who changes it, for the audit trail.
        ip: The caller's address, for the audit trail.

    Returns:
        The stored key.
    """
    key.value = value or new_key()
    key.enabled = True
    validated(key)
    record(session, actor, "key.value", key.name, ip)
    session.commit()
    session.refresh(key)
    sync_keys(config, session)
    return key
