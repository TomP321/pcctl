"""Backend readiness endpoint."""

from fastapi import APIRouter, Request
from sqlalchemy import text

from ..context import context


def router() -> APIRouter:
    """Build the readiness router."""
    routes = APIRouter()

    @routes.get("/health")
    def health(request: Request) -> dict[str, str]:
        """Check the database connection."""
        with context(request).db.session() as session:
            session.execute(text("SELECT 1"))
        return {"status": "ok"}

    return routes
