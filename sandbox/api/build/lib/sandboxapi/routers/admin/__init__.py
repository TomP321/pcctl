"""Collect the administration resource routers."""

from importlib import import_module
from pkgutil import iter_modules

from fastapi import APIRouter, Depends

from ...security.sessions import require_admin


def router() -> APIRouter:
    """Register each resource module under the administration prefix.

    Returns:
        The router of every administration resource, for logged users only.
    """
    routes = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)], include_in_schema=False)
    for module in sorted(iter_modules(__path__), key=lambda entry: entry.name):
        if not module.ispkg:
            routes.include_router(import_module(f"{__name__}.{module.name}").router())
    return routes
