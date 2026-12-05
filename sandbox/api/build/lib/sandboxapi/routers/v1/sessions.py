"""Version one session listing."""

from fastapi import APIRouter, Depends, Request
from starlette.responses import StreamingResponse

from ...models.api_key import KeyType
from ...monitor_proxy import proxy
from ...security.api_keys import require_key


def router() -> APIRouter:
    """Expose sessions to program credentials."""
    routes = APIRouter()

    @routes.get("/sessions", dependencies=[Depends(require_key(KeyType.api))])
    async def sessions(request: Request) -> StreamingResponse:
        """List recorded sessions."""
        return await proxy(request, "sessions")

    return routes
