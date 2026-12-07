"""The updates the sandbox can take, and the model suggestions the admin dismisses."""

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request

from ...agent_accounts import MODEL
from ...audit import record
from ...context import Context, client_ip, context
from ...errors import AdminError
from ...launcher_control import call_launcher
from ...models.user import User
from ...security.sessions import require_admin
from ...software_updates import SUGGESTED_AGENTS, cached, dismiss, read_dismissed, updates_document


def check(state: Context, *, refresh: bool) -> dict[str, Any]:
    """Compare what the sandbox runs with what is published.

    Args:
        state: The runtime services.
        refresh: Read the sources again even when the cached answer is fresh.

    Returns:
        The document of software_updates.updates_document.
    """
    status = call_launcher(state, "GET", "/accounts/status")
    report, deployment = status.get("report"), status.get("deployment")
    deployment = deployment if isinstance(deployment, dict) else {}
    upstream, checked = cached(state.upstream, state.web, deployment.get("image"), refresh=refresh)
    return updates_document(
        report if isinstance(report, dict) else None,
        deployment,
        upstream,
        read_dismissed(state.settings.accounts),
        datetime.fromtimestamp(checked, UTC).isoformat(),
    )


def router() -> APIRouter:
    """Build the updates router.

    Returns:
        The router of /admin/updates.
    """
    routes = APIRouter(prefix="/updates")

    @routes.get("")
    def show_updates(request: Request, *, refresh: bool = False) -> dict[str, Any]:
        """List the installed and published versions and the suggested updates."""
        return check(context(request), refresh=refresh)

    @routes.post("/dismiss")
    def dismiss_model(
        request: Request,
        agent: Annotated[str, Body()],
        model: Annotated[str, Body(max_length=100)],
        user: Annotated[User, Depends(require_admin)],
    ) -> dict[str, Any]:
        """Stop suggesting a model to an agent."""
        if agent not in SUGGESTED_AGENTS or not MODEL.fullmatch(model):
            raise AdminError(422, "Name claude or codex and a model.")
        state = context(request)
        dismiss(state.settings.accounts, agent, model)
        with state.db.session() as session:
            record(session, user.username, "updates.model_dismissed", f"{agent} {model}", client_ip(request))
            session.commit()
        return check(state, refresh=False)

    return routes
