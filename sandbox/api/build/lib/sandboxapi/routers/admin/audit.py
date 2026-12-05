"""The audit trail, newest first."""

from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel
from sqlmodel import col, select

from ...context import context
from ...models.audit import Audit


class AuditView(BaseModel):
    """One administrative event."""

    id: int
    time: int
    user: str
    action: str
    target: str
    client_ip: str


def router() -> APIRouter:
    """Build the audit router.

    Returns:
        The router of /admin/audit.
    """
    routes = APIRouter(prefix="/audit")

    @routes.get("")
    def list_audit(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        before: Annotated[int | None, Query(ge=1)] = None,
    ) -> list[AuditView]:
        """List events, newest first, a page at a time."""
        query = select(Audit).order_by(col(Audit.id).desc()).limit(limit)
        if before is not None:
            query = query.where(col(Audit.id) < before)
        with context(request).db.session() as session:
            return [AuditView.model_validate(row, from_attributes=True) for row in session.exec(query).all()]

    return routes
