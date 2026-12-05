"""Typed application state and request identity."""

from dataclasses import dataclass, field
from threading import Lock
from typing import cast

from fastapi import Request

from .configuration import Settings
from .database import Database


@dataclass(frozen=True)
class Context:
    """Runtime services."""

    settings: Settings
    db: Database
    dummy_hash: str
    login_lock: Lock = field(default_factory=Lock)


def context(request: Request) -> Context:
    """Retrieve the runtime services."""
    return cast(Context, request.app.state.context)


def client_ip(request: Request) -> str:
    """Return the client address resolved by the trusted proxy middleware."""
    return request.client.host if request.client else ""
