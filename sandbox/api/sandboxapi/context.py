"""Typed application state and request identity."""

from dataclasses import dataclass, field
from threading import Lock
from typing import cast

import httpx
from fastapi import Request

from .configuration import Settings
from .database import Database
from .software_updates import UpstreamCache


@dataclass(frozen=True)
class Context:
    """Runtime services."""

    settings: Settings
    db: Database
    dummy_hash: str
    login_lock: Lock = field(default_factory=Lock)
    launcher: httpx.Client = field(default_factory=lambda: httpx.Client(timeout=10))
    finished_logins: set[str] = field(default_factory=set)
    finished_lock: Lock = field(default_factory=Lock)
    upstream: UpstreamCache = field(default_factory=UpstreamCache)
    web: httpx.Client = field(default_factory=lambda: httpx.Client(timeout=10, follow_redirects=True))


def context(request: Request) -> Context:
    """Retrieve the runtime services."""
    return cast(Context, request.app.state.context)


def client_ip(request: Request) -> str:
    """Return the client address resolved by the trusted proxy middleware."""
    return request.client.host if request.client else ""
