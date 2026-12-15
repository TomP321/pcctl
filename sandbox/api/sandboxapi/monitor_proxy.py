"""Stream monitor responses through authenticated endpoints."""

from collections.abc import AsyncIterator
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request
from sqlmodel import select
from starlette.responses import StreamingResponse

from .audit import record
from .context import client_ip, context
from .models.api_key import ApiKey
from .security.sessions import csrf, current_user

HEADERS = ("range", "content-type", "content-disposition", "content-range", "accept-ranges", "content-length")
# the changes the monitor accepts, with the audit action each one leaves
CHANGES = {"DELETE": "session.deleted", "PUT": "session.renamed"}


async def proxy(request: Request, path: str, username: str = "") -> StreamingResponse:
    """Forward a monitor request and stream the upstream response."""
    state = context(request)
    if any(part in {".", ".."} for part in path.split("/")):
        raise HTTPException(400, "Invalid monitor path")
    with state.db.session() as session:
        key = session.exec(select(ApiKey).where(ApiKey.name == "admin-ui")).one()
        headers = {name: request.headers[name] for name in HEADERS if name in request.headers}
        headers["X-API-Key"] = key.value
        headers["Accept-Encoding"] = "identity"
    client: httpx.AsyncClient = request.app.state.monitor
    upstream = client.build_request(
        request.method,
        state.settings.monitor_url + "/monitor/" + quote(path, safe="/"),
        params=request.query_params,
        headers=headers,
        content=request.stream() if request.method in CHANGES else None,
    )
    try:
        response = await client.send(upstream, stream=True)
    except httpx.HTTPError as error:
        raise HTTPException(502, "Monitor unavailable") from error
    if request.method in CHANGES and response.is_success:
        with state.db.session() as session:
            record(session, username, CHANGES[request.method], path, client_ip(request))
            session.commit()
    outgoing = {name: response.headers[name] for name in HEADERS if name in response.headers}
    content_type = response.headers.get("content-type", "")
    if content_type.startswith("text/html"):
        outgoing["Content-Security-Policy"] = (
            "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; style-src 'unsafe-inline'; img-src data: blob:"
        )
    elif not content_type.startswith("application/pdf"):
        outgoing["Content-Security-Policy"] = "sandbox; default-src 'none'"
    outgoing["Cache-Control"] = "no-store"

    async def body() -> AsyncIterator[bytes]:
        """Close the upstream response even if the client disconnects."""
        try:
            if response.is_stream_consumed:
                yield response.content
            else:
                async for chunk in response.aiter_raw():
                    yield chunk
        finally:
            await response.aclose()

    return StreamingResponse(body(), status_code=response.status_code, headers=outgoing)


def router() -> APIRouter:
    """Expose monitor routes to browser sessions."""
    routes = APIRouter()

    @routes.api_route("/monitor/{path:path}", methods=["GET", "HEAD", "PUT", "DELETE"], include_in_schema=False)
    async def monitor(request: Request, path: str) -> StreamingResponse:
        """Require a session and protect mutations from CSRF."""
        user = current_user(request)
        if request.method != "GET" and request.method != "HEAD":
            csrf(request)
        return await proxy(request, path, user.username)

    return routes
