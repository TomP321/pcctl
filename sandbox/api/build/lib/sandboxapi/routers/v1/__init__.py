"""Collect version-one resource routers."""

from importlib import import_module
from pkgutil import iter_modules

from fastapi import APIRouter


def router() -> APIRouter:
    """Register each resource module under the version prefix."""
    routes = APIRouter(prefix="/v1")
    for module in sorted(iter_modules(__path__), key=lambda entry: entry.name):
        if not module.ispkg:
            resource = import_module(f"{__name__}.{module.name}")
            routes.include_router(resource.router())
    return routes
