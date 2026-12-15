"""Stop a session: its container and those of its tasks, through the launcher."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from ...audit import record
from ...context import client_ip, context
from ...launcher_control import call_launcher
from ...models.user import User
from ...security.sessions import require_admin

# a container being created holds the launcher's lock until Docker answers
STOP_TIMEOUT_S = 60


def router() -> APIRouter:
    """Build the sessions router.

    Returns:
        The router of /admin/sessions.
    """
    routes = APIRouter(prefix="/sessions")

    @routes.post("/{session_id}/stop")
    def stop_session(
        request: Request, session_id: UUID, user: Annotated[User, Depends(require_admin)]
    ) -> dict[str, Any]:
        """Stop the session's containers now; the launcher does not start them again."""
        state = context(request)
        answer = call_launcher(state, "POST", "/sessions/stop", {"session": str(session_id)}, STOP_TIMEOUT_S)
        with state.db.session() as session:
            record(session, user.username, "session.stopped", str(session_id), client_ip(request))
            session.commit()
        return answer

    return routes
