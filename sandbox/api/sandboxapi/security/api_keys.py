"""API key authorization by key type and client network."""

import time
from collections.abc import Callable
from ipaddress import ip_address, ip_network
from typing import Annotated

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, update
from sqlmodel import col, select

from ..context import client_ip, context
from ..models.api_key import ApiKey, KeyType


def allowed(ip: str, networks: list[str]) -> bool:
    """Check the client address against the permitted networks."""
    try:
        return not networks or any(ip_address(ip) in ip_network(network, strict=False) for network in networks)
    except ValueError:
        return False


def require_key(kind: KeyType) -> Callable[..., ApiKey]:
    """Create an authorization dependency for a key type.

    Args:
        kind: The type of key the endpoint accepts.

    Returns:
        A FastAPI dependency returning the authorized key.
    """

    def check_key(
        request: Request,
        header: Annotated[str | None, Security(APIKeyHeader(name="X-API-Key", auto_error=False))],
        bearer: Annotated[HTTPAuthorizationCredentials | None, Security(HTTPBearer(auto_error=False))],
    ) -> ApiKey:
        """Check a supplied credential and update its use time."""
        value = header or (bearer.credentials if bearer else "")
        with context(request).db.session() as session:
            key = session.exec(select(ApiKey).where(ApiKey.value == value)).first()
            if key is None or not key.enabled:
                raise HTTPException(401, "Invalid API key")
            if key.type != kind or not allowed(client_ip(request), key.allowed_ips):
                raise HTTPException(403, "API key not permitted")
            now = int(time.time())
            if key.last_used is None or now - key.last_used >= 60:
                session.execute(
                    update(ApiKey)
                    .where(
                        col(ApiKey.id) == key.id,
                        or_(col(ApiKey.last_used).is_(None), col(ApiKey.last_used) <= now - 60),
                    )
                    .values(last_used=now)
                )
                session.commit()
                session.refresh(key)
            return key

    return check_key
